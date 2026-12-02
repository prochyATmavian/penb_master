"""Causal MethodB draw -> DHW source/aux -> PV/battery -> surplus charge.

The draw uses the preceding water state, so this hour's downstream electric
need is known before allocating PV. No previous thermal module is changed.
Only a periodic boundary is solved for the two owned physical stocks.
"""
import math
from types import SimpleNamespace
from . import penb_auxiliary, penb_pv_storage, penb_thermal_store15316 as core


def response(configuration, required):
    water=configuration.hot_water;g=water.generator
    if (g.kind=='none' or configuration.dhw_distribution is not None
            or water.shared_detailed_scope is not None
            or any(z.future_fitout is not None and z.future_fitout.dhw is not None
                   for z in configuration.zones.values())):
        raise ValueError('Elektrický předehřev potřebuje vlastní souhrnnou TV a jeden doložený faktor dohřevu.')
    performance=g.seasonal_heat_pump.dhw.factor() if g.seasonal_heat_pump is not None else g.performance
    from .penb_fuel_basis import to_net
    conversion=float(to_net([1.],g.fuel_energy_basis,g.fuel_hhv_lhv_ratio)[0][0])if g.kind=='boiler'else 1.
    if g.auxiliary_input is None:
        powers=[g.auxiliary_active_w/1000]*8760;continuous=False
    else:
        aux=g.auxiliary_input
        power,_,_=penb_auxiliary.controlled_power(aux,reference=False)
        fractions=aux.operating_fraction
        powers=[power*v/1000 for v in fractions] if isinstance(fractions,list) else [power*fractions/1000]*8760
        continuous=aux.operation=='continuous'
    if len(powers)!=8760:raise ValueError('Elektrický dohřev vyžaduje úplný kalendář pomocné energie.')
    loss=(water.storage_l*water.storage_loss_wh_l_day+water.pipe_length_m*water.pipe_loss_wh_m_day)/24000
    def at(i,preheat):
        gross=required[i]+loss-preheat
        if gross < -1e-9:raise ArithmeticError('Předehřev překročil potřebné teplo elektrického dohřevu.')
        gross=max(0.,gross)
        generation=gross/performance*conversion
        aux=powers[i] if continuous or gross>1e-9 else 0.
        return generation,aux
    return at


def calculate(bridge,spec,configuration,thermal,required,original_source):
    n=bridge.YEAR
    source=original_source['epb_electricity_kwh']
    original=source['dhw']
    other=[math.fsum(v[i] for use,v in source.items() if use!='dhw') for i in range(n)]
    pv=original_source['pv_net_production_kwh'];non=original_source['non_epb_electricity_kwh']
    respond=response(configuration,required)
    electric_source=configuration.hot_water.generator.carrier=='electricity'
    for i,value in enumerate(original):
        generation,aux=respond(i,0.)
        bridge._close(value,(generation if electric_source else 0.)+aux,'Original DHW electric response hour'+str(i+1))
    ambient=bridge.ambient_profile(spec,thermal)
    request=bridge.build(spec,required,ambient,[0.]*n,configuration.hot_water.cold_c,configuration.hot_water.hot_c)
    battery=configuration.pv.battery_subsystem.battery if configuration.pv.battery_subsystem is not None else None
    electrical=SimpleNamespace(battery=battery,prescribed_opening_stock_origin='source_documented_PV_only',
        pv_net_production_kwh=[0.],non_epb_electricity_kwh=[0.])

    def run(initial,capture=False):
        b,t=initial;surplus=[];outputs=[];generator=[];electric=[]
        for i in range(n):
            # The unchanged MethodB step withdraws before it charges.
            request.available_heater_heat_kwh[i]=0.
            q=core._step(request,t,i)['dhw_output_kwh']
            generation,aux=respond(i,q)
            electrical.pv_net_production_kwh[0]=pv[i]
            electrical.non_epb_electricity_kwh[0]=non[i]
            b,rows=penb_pv_storage._battery_cycle(electrical,[other[i]+(generation if electric_source else 0.)+aux],b,capture=True)
            available=rows[0]['pv_surplus_after_battery_kwh']
            request.available_heater_heat_kwh[i]=min(available,spec.heater_ac_power_kw)
            row=core._step(request,t,i)
            if not 0<=row['temperature_end_c']<=110:
                raise ValueError('Společný vodní předehřev je mimo platný rozsah 0–110 °C.')
            if not math.isclose(row['dhw_output_kwh'],q,rel_tol=0,abs_tol=1e-12):
                raise ArithmeticError('Nabíjení změnilo již určený odběr stejného kroku.')
            t=row['temperature_end_c']
            if capture:
                surplus.append(available);outputs.append(q);generator.append(generation)
                electric.append((generation if electric_source else 0.)+aux)
        return (b,t),dict(surplus=surplus,outputs=outputs,generator=generator,electric=electric,
                         carrier=configuration.hot_water.generator.carrier)

    initial=(0.,max(0.,min(configuration.hot_water.cold_c,*ambient)))
    for iteration in range(256):
        final,_=run(initial)
        if max(abs(a-b) for a,b in zip(initial,final))<1e-9:break
        initial=final
    else:
        raise ArithmeticError('Společná periodická hranice FVE, baterie a vodního předehřevu se neuzavřela; nelze doplnit počáteční energii.')
    final,ports=run(initial,True)
    record=bridge.calculate(spec,required,ambient,ports['surplus'],configuration.hot_water.cold_c,configuration.hot_water.hot_c)
    for i,(row,wanted) in enumerate(zip(record['hourly'],ports['outputs'],strict=True)):
        if abs(row['preheat_delivered_kwh']-wanted)>1e-7:
            raise ArithmeticError('Společný a samostatný periodický vodní stav mají odlišný odběr; doložte jiné řízení zásobníku.')
    record['causal_DHW_control']=dict(
        method='MethodB_draw_DHW_source_and_aux_PV_battery_then_surplus_charge',
        source_carrier=configuration.hot_water.generator.carrier,
        hourly_source_response_verified=True,periodic_map_evaluations=iteration+2,
        initial_battery_kwh=initial[0],final_battery_kwh=final[0],
        initial_water_c=initial[1],final_water_c=final[1],
        maximum_joint_state_residual=max(abs(a-b) for a,b in zip(initial,final)),
        downstream_generator_input_kwh=math.fsum(ports['generator']),
        downstream_electricity_kwh=math.fsum(ports['electric']),
        source_response_is_not_an_equipment_authentication=True)
    if electric_source:record['causal_electric_DHW_control']=record['causal_DHW_control']
    return record,ports


def verify_source(bridge,original,current,ports):
    a=original['epb_electricity_kwh'];b=current['epb_electricity_kwh']
    bridge.unchanged_upstream_electricity({k:v for k,v in a.items()if k!='dhw'},
                                        {k:v for k,v in b.items()if k!='dhw'})
    for i,(actual,expected) in enumerate(zip(b['dhw'],ports['electric'],strict=True)):
        if abs(actual-expected)>1e-7:
            raise ArithmeticError('Čerstvý elektrický zdroj TV neodpovídá společnému hodinovému řízení: '+str(i+1))
    if ports['carrier']!='electricity':
        for actual,expected in zip(current['other_carriers_kwh'][ports['carrier']]['dhw'],ports['generator'],strict=True):
            bridge._close(actual,expected,'Current residual non-electric DHW source')
    return dict(method='causal_current_DHW_electric_response',hours_checked=8760,
        residual_electricity_sha256=bridge.digest(b),original_electricity_sha256=bridge.digest(a),
        downstream_generator_input_sha256=bridge.digest(ports['generator']),
        only_DHW_source_may_change=True,guard_is_not_an_upstream_source_acceptance=True)
