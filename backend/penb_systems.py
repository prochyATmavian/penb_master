"""Hourly explicit system factors and conservative PV/storage dispatch.

Factors are declared inputs, not a claim of detailed EN15316 equipment models.
All energy states, recoverable heat, regulated/unregulated loads stay separate.
"""
import math
import hashlib
import json
import numpy as np
from .penb_normative import CZ_NREN
from .penb_reference_hvac import COOLING_EER, COOLING_DISTRIBUTION_INSIDE, COOLING_EMISSION
from .penb_ventilation_fans import per_fan_power_w
from .penb_future_fitout import fan_basis, reject_duplicate_cooling, replace_cooling_delivery
from .penb_hydronics import allocate
from . import penb_boiler,penb_distribution,penb_shared_supply,penb_dhw_distribution,penb_auxiliary,penb_fuel_basis,penb_heat_pump,penb_heat_pump_seasonal,penb_passive_heat_recovery
from . import penb_fitout_heat_water,penb_fitout_humidity,penb_iso52000,penb_pv15316,penb_pv_accounting

USES=['heating','cooling','ventilation','humidity','dhw','lighting','auxiliary']


def heating_supply(required,configuration,*,include_operating_series=False,primary_output_limit=None):
    """Dedicated heating sources; no shared DHW capacity or averaged COP."""
    nh=len(required); sources=configuration.sources
    capacities=[np.full(nh,s.available_power_kw) if isinstance(s.available_power_kw,(int,float)) else np.asarray(s.available_power_kw) for s in sources]
    if any(len(v)!=nh for v in capacities):raise ValueError('Dostupné výkony neodpovídají hodinám potřeby.')
    if primary_output_limit is not None:
        if len(sources)<2 or primary_output_limit.keys() != {sources[0].id}:
            raise ValueError('Omezení tabulkového pokrytí patří prvnímu zdroji s doloženým dohřevem.')
        limit = np.asarray(primary_output_limit[sources[0].id])
        if limit.shape != (nh,) or not np.isfinite(limit).all() or np.any(limit<0.):
            raise ValueError('Mez výroby TČ vyžaduje úplnou nezápornou hodinovou řadu.')
    output=np.zeros((len(sources),nh));unmet=np.zeros(nh);skipped=np.zeros(len(sources),dtype=int)
    for n,q in enumerate(required):
        available=[float(v[n]) for v in capacities]
        if configuration.below_minimum_heat_pump_control=='use_following_sources':
            # Explicit BAC priority: the next physical plant takes small loads;
            # do not erase a load or emulate an unimplemented cycling model.
            remaining=float(q)
            for i,s in enumerate(sources):
                part=min(remaining,available[i])
                if s.heat_pump_profile is not None and part>0:
                    p=s.heat_pump_profile.at(n)
                    if part<p.full_load_output_kw*p.minimum_continuous_load_ratio-1e-12:
                        available[i]=0.;part=0.;skipped[i]+=1
                remaining-=part
        if primary_output_limit is None:
            values,unmet[n]=allocate(float(q),available,configuration.dispatch)
        else:
            lead = min(q,available[0],limit[n])
            backup,unmet[n] = allocate(float(q-lead),available[1:],configuration.dispatch)
            values = [lead,*backup]
        output[:,n]=values
    maximum=float(unmet.max())
    if maximum>1e-8:
        n=int(unmet.argmax())
        raise ValueError(f'Zdroje vytápění nepokryjí potřebu v hodině {n+1}: chybí {unmet[n]:.6g} kWh; ideální výkon se nesmí zaměnit za dodané teplo.')
    inputs=np.zeros_like(output);aux=np.zeros_like(output);recoverable={};details=[];fuel_audits=[]
    source_heat_overrides={}
    for i,s in enumerate(sources):
        detail=None
        if s.seasonal_heat_pump is not None:
            r=penb_heat_pump_seasonal.evaluate(s.seasonal_heat_pump,output[i],service='heating')
            inputs[i]=r['electricity_input_kwh'];source_heat_overrides[i]=r['source_heat_kwh']
            aux[i]=(output[i]>1e-9)*s.auxiliary_active_w/1000
            detail={k:v for k,v in r.items() if not isinstance(v,np.ndarray)}
            detail.update(annual_electricity_kwh=float(inputs[i].sum()),annual_source_heat_kwh=float(r['source_heat_kwh'].sum()))
        elif s.heat_pump_profile is not None:
            r=penb_heat_pump.evaluate(s.heat_pump_profile,output[i])
            inputs[i]=r['electricity_input_kwh']
            # Included auxiliaries are already in the rated COP and input;
            # neither electricity nor environmental energy gets added twice.
            source_heat_overrides[i]=r['source_heat_kwh']
            detail=dict(method=r['method'],implementation_sha256=r['implementation_sha256'],
                source_basis=s.heat_pump_profile.source_basis.model_dump(mode='json'),
                operating_conditions_basis=s.heat_pump_profile.performance_at_actual_conditions_basis.model_dump(mode='json'),
                annual_electricity_kwh=float(r['electricity_input_kwh'].sum()),
                included_nonadditive_auxiliary_kwh=float(r['included_auxiliary_electricity_kwh'].sum()),
                annual_source_heat_kwh=float(r['source_heat_kwh'].sum()),
                powered_idle_hours=r['modes'].count('powered_idle'),off_hours=r['modes'].count('off'),
                minimum_active_load_ratio=float(min((v for v,q in zip(r['load_ratio'],output[i]) if q>0),default=0)),
                performance_interpolation=r['performance_interpolation'],
                part_load_cycling_implemented=False,complete_standard_accepted=False)
        elif s.boiler_profile is None:
            inputs[i]=output[i]/s.performance
            aux[i]=(output[i]>1e-9)*s.auxiliary_active_w/1000
        else:
            b=s.boiler_profile
            r=penb_boiler.evaluate(b.equipment,output[i],*[b.array(key,nh) for key in ['operating_hours','mean_water_c','return_water_c','ambient_c']])
            inputs[i]=r['fuel_input_hhv_kwh'];aux[i]=r['auxiliary_electricity_kwh']
            if b.recoverable_zone_id is not None:
                recoverable.setdefault(b.recoverable_zone_id,np.zeros(nh))
                recoverable[b.recoverable_zone_id]+=r['recoverable_to_room_kwh']
            detail=dict(method=b.equipment.method,
                operating_hours=float(b.array('operating_hours',nh).sum()),
                maximum_load_fraction=float(r['load_fraction'].max()),
                maximum_balance_error_kwh=float(r['balance_error_kwh'].max()),
                annual_flows_kwh={k:float(v.sum()) for k,v in r.items() if k.endswith('_kwh') and k!='balance_error_kwh'},
                standby_without_heating_kwh=float(inputs[i][output[i]==0].sum()),
                recoverable_zone_id=b.recoverable_zone_id,source_basis=b.source_basis.model_dump(),
                equipment_source_basis=b.equipment.source_basis.model_dump(),implementation_sha256=penb_boiler.IMPLEMENTATION_SHA256)
        audit=None
        if s.kind=='boiler':
            ratio=s.boiler_profile.equipment.fuel_hhv_lhv_ratio if s.boiler_profile else s.fuel_hhv_lhv_ratio
            inputs[i],audit=penb_fuel_basis.to_net(inputs[i],s.performance_basis,ratio)
        details.append(detail);fuel_audits.append(audit)
    ambient=np.array([source_heat_overrides.get(i,output[i]-inputs[i]) if s.kind=='heat_pump' else np.zeros(nh) for i,s in enumerate(sources)])
    carriers={k:sum(inputs[i] for i,s in enumerate(sources) if s.carrier==k) for k in {s.carrier for s in sources}}
    error=float(np.max(np.abs(output.sum(axis=0)-required)))
    if error>1e-8:raise ArithmeticError('Rozdělení zdrojů neuzavírá potřebu tepla.')
    operating_series = {}
    if include_operating_series:
        for i, source in enumerate(sources):
            hours = (source.boiler_profile.array('operating_hours', nh) if source.boiler_profile is not None
                else np.ones(nh))
            power = np.divide(capacities[i], hours, out=np.zeros(nh), where=hours > 0.)
            operating_series[source.id] = dict(output=output[i], carrier_input=inputs[i],
                operating_hours=(output[i] > 0.) * hours, available_power_kw=power)
    return dict(carriers=carriers,ambient=ambient.sum(axis=0),auxiliary=aux.sum(axis=0),recoverable=recoverable,
        **(dict(operating_series=operating_series) if include_operating_series else {}),
        generator_input=inputs.sum(axis=0),delivered=inputs.sum(axis=0)+ambient.sum(axis=0),
        maximum_balance_error_kwh=error,maximum_unmet_kwh=maximum,
        sources=[dict(id=s.id,kind=s.kind,carrier=s.carrier,performance=s.performance,
            performance_basis=s.performance_basis,
            fuel_basis_audit=fuel_audits[i],
            useful_output_kwh=float(output[i].sum()),carrier_input_kwh=float(inputs[i].sum()),
            ambient_input_kwh=float(ambient[i].sum()),auxiliary_kwh=float(aux[i].sum()),
            active_hours=int(np.count_nonzero(output[i]>1e-9)),below_minimum_load_skipped_hours=int(skipped[i]),
            minimum_load_control_basis=configuration.minimum_load_control_basis.model_dump(mode='json') if configuration.minimum_load_control_basis else None,
            equipment_calculation=details[i],source_basis=s.source_basis.model_dump()) for i,s in enumerate(sources)])


def photovoltaic_dispatch(regulated,other,dhw_need,irradiation,configuration,*,array_inputs=None):
    """PV-only battery, then surplus-only immersion, with periodic initial state.

    kWh per one-hour step, balanced mixing of simultaneous regulated/other load.
    Export credit is explicit and never silently treated as eligible.
    """
    p=configuration;reg=np.asarray(regulated,dtype=float);oth=np.asarray(other,dtype=float);need=np.asarray(dhw_need,dtype=float)
    generation_audit=None
    if p.normative_production is not None:
        # Revalidate here too: internal scenario builders may mutate a model
        # after HTTP validation, which must not enable an unsupported branch.
        p=type(p).model_validate(p.model_dump(mode='json'))
        radiation=penb_iso52000.irradiation_from_mean_irradiance(irradiation,1.)
        request=penb_pv15316.PVProduction(method='hourly',source_basis=p.normative_production.source_basis,
            peak_power=p.normative_production.peak_power,performance=p.normative_production.performance,
            azimuth_deg=p.azimuth_deg,tilt_deg=p.tilt_deg,shading=p.normative_production.shading,
            irradiation_kwh_m2=(np.asarray(radiation['irradiation_wh_m2'])/1000).tolist())
        production=penb_pv15316.calculate(request)
        sun=np.asarray(production['series']['production_kwh'])
        array_audit = {}
        if p.array_planes:
            if not array_inputs or [a['id'] for a in array_inputs] != [a.id for a in p.array_planes]:
                raise ValueError('Normová výroba vyžaduje všechna zadaná pole a jejich hodinové výsledky.')
            per_plane = np.asarray([a['normative_net_kwh'] for a in array_inputs],dtype=float)
            total = per_plane.sum(axis=0)
            if total.shape != sun.shape or not np.allclose(total,sun,rtol=1e-12,atol=1e-12):
                raise ValueError('Součet hodinové výroby polí neodpovídá vstupu společné elektrické bilance.')
            sun = total
            array_audit['array_production'] = [{k:a[k] for k in ('id','capacity_kwp','azimuth_deg',
                'tilt_deg','annual_net_kwh','equation','basis','implementation_sha256')} for a in array_inputs]
        generation_audit={k:v for k,v in production.items() if k not in ['series','input']}
        generation_audit.update(array_audit)
        generation_audit.update(configuration=p.normative_production.model_dump(mode='json'),
            azimuth_deg=p.azimuth_deg,tilt_deg=p.tilt_deg,
            solar_input_unit='mean W/m² over one hour; converted once to kWh/m²',
            solar_input_sha256=hashlib.sha256(json.dumps(list(irradiation),separators=(',',':'),allow_nan=False).encode()).hexdigest(),
            plane_irradiation_total_kwh_m2=float(np.sum(request.irradiation_kwh_m2)),
            legacy_performance_ratio_used=False,legacy_inverter_clipping_used=False,
            allocation='ISO52000 EPB priority without electrical storage or export benefit',
            reference_production='absent; actual production choices never inherited')
    else:
        sun=np.minimum(p.inverter_kw,np.asarray(irradiation)*p.capacity_kwp*p.performance_ratio/1000)
    if any(not np.isfinite(a).all() or np.any(a<0) for a in [reg,oth,need,sun]):raise ValueError('Neplatný hodinový vstup elektrické bilance.')
    if not len(reg) or not (len(reg)==len(oth)==len(need)==len(sun)):raise ValueError('Neshodný nebo nulový počet hodin elektrické bilance.')
    if p.battery_subsystem is not None:
        from . import penb_battery_project
        generation_audit['allocation']='Declared PV-only battery subsystem; physical ports separate from allocated service-input/loss book.'
        return penb_battery_project.dispatch(reg,oth,sun,p,generation_audit)
    # Cyclic future24h demand, not annual/seasonal presence of any demand.
    # Include the current step and a draw exactly24h later, never25h later.
    preheat_permitted=np.ones(len(need),dtype=bool)
    if p.preheat_operation=='draw_within_24h':
        preheat_permitted=np.zeros(len(need),dtype=bool)
        for offset in range(25):preheat_permitted|=np.roll(need>0,-offset)
    start_b=0.;start_t=0.;converged=False
    for cycle in range(12):
        battery=start_b;tank=start_t;rows=[];maximum_error=0.
        for i,(load,other_load,q,pv) in enumerate(zip(reg,oth,need,sun)):
            b0,t0=battery,tank
            standing=min(tank,p.preheat_standing_loss_kw*tank/p.preheat_capacity_kwh) if p.preheat_capacity_kwh else 0.
            tank-=standing;preheat=min(tank,q);tank-=preheat
            total=load+other_load
            direct=min(total,pv);remaining_load=total-direct;surplus=pv-direct
            output=min(remaining_load,p.battery_power_kw,battery*p.discharge_efficiency)
            battery-=output/p.discharge_efficiency
            charge=min(surplus,p.battery_power_kw,max(0,p.battery_kwh-battery)/p.charge_efficiency)
            battery+=charge*p.charge_efficiency;surplus-=charge
            immersion=min(surplus,p.immersion_kw,max(0,p.preheat_capacity_kwh-tank)) if preheat_permitted[i] else 0.
            tank+=immersion;surplus-=immersion
            grid=remaining_load-output
            regulated_share=load/total if total else 0.
            pv_regulated=min(load,pv) if generation_audit is not None else (direct+output)*regulated_share
            loss=charge*(1-p.charge_efficiency)+output*(1/p.discharge_efficiency-1)
            electric_error=abs(pv+grid-total-immersion-surplus-loss-(battery-b0))
            thermal_error=abs(immersion-preheat-standing-(tank-t0))
            maximum_error=max(maximum_error,electric_error,thermal_error)
            if maximum_error>1e-8:raise ArithmeticError('Neuzavřená bilance FVE, baterie nebo předehřevu.')
            rows.append(dict(pv_kwh=float(pv),grid_all_kwh=float(grid),grid_regulated_kwh=float(load-pv_regulated),
                onsite_regulated_kwh=float(pv_regulated),other_load_kwh=float(other_load),battery_charge_kwh=float(charge),
                battery_discharge_kwh=float(output),battery_loss_kwh=float(loss),battery_soc_kwh=float(battery),
                immersion_kwh=float(immersion),preheat_delivered_kwh=float(preheat),preheat_loss_kwh=float(standing),
                preheat_soc_kwh=float(tank),preheat_charging_permitted=bool(preheat_permitted[i]),export_kwh=float(surplus),balance_error_kwh=maximum_error))
        if max(abs(battery-start_b),abs(tank-start_t))<1e-8:
            converged=True;break
        start_b,start_t=battery,tank
    if not converged:raise ArithmeticError('Roční stav baterie nebo předehřevu se neustálil; energie se nesmí vytvořit z počátečního stavu.')
    return dict(hourly=rows,preheat_operation=p.preheat_operation,periodic_cycles=cycle+1,initial_battery_kwh=start_b,final_battery_kwh=battery,
        **(dict(photovoltaic_production_audit=generation_audit) if generation_audit is not None else {}),
        initial_preheat_kwh=start_t,final_preheat_kwh=tank,maximum_balance_error_kwh=maximum_error,
        totals={key:math.fsum(r[key] for r in rows) for key in rows[0] if key.endswith('_kwh') and 'soc' not in key and key!='balance_error_kwh'})


def calculate(thermal,services,configuration,*,reference=False,reference_purpose=None,heating_emission=None,local_cold_context=None,include_hourly_carriers=False):
    if reference and configuration.renewable_hub is not None and any(b.dhw_system is not None for b in configuration.renewable_hub.heat_bindings):
        from .penb_renewable_project import reference_main
        return reference_main(thermal,services,configuration,_calculate,reference_purpose=reference_purpose,
            heating_emission=heating_emission,local_cold_context=local_cold_context,include_hourly_carriers=include_hourly_carriers)
    if not reference and configuration.renewable_hub is not None:
        from .penb_renewable_project import calculate_main
        return calculate_main(thermal,services,configuration,_calculate,
            reference=False,reference_purpose=None,heating_emission=heating_emission,
            local_cold_context=local_cold_context,include_hourly_carriers=include_hourly_carriers)
    result=_calculate(thermal,services,configuration,reference=reference,reference_purpose=reference_purpose,
        heating_emission=heating_emission,local_cold_context=local_cold_context,include_hourly_carriers=include_hourly_carriers)
    if configuration.pv.stored_export_evidence is not None:
        from .penb_stored_pv_export import apply
        result=apply(result,configuration,reference=reference)
    return result


def _calculate(thermal,services,configuration,*,reference=False,reference_purpose=None,heating_emission=None,local_cold_context=None,include_hourly_carriers=False):
    if not reference:
        penb_shared_supply.verify_heat_pump_handoff(configuration.shared_heating_dhw_supply, services)
    if not reference and services.get('fitout_ahu_heating_source_zones'):
        raise ValueError('Skutečný zdroj vyhrazený pro VZT vyžaduje výpočet se samostatným portem ohřívače vzduchu.')
    if reference_purpose not in (None,'classification','requirement') or (not reference and reference_purpose is not None):
        raise ValueError('Účel reference musí patřit skutečnému referenčnímu volání.')
    if heating_emission is not None and reference:
        raise ValueError('Skutečné hodinové korekce sdílení se nesmějí přenést do české reference.')
    if not reference and (getattr(configuration,'heating_emission',None) is not None or getattr(configuration,'heating_emissions_by_zone',None) is not None) and heating_emission is None:
        raise ValueError('Zvolené hodinové sdílení vyžaduje oba skutečně přepočtené M2 porty.')
    if not reference and configuration.pv.thermal_preheater is not None:
        from . import penb_thermal_store_project
        return penb_thermal_store_project.calculate_main(thermal,services,configuration,calculator=_calculate)
    c=configuration; ids=list(services['zones']);nz=len(ids);nh=8760
    stratified = None if reference else c.stratified_dhw_store
    combined = None if reference else c.combined_stratified_store
    combined_book = None
    if combined is not None and local_cold_context is not None:
        raise ValueError('Společný vrstvený zásobník vyžaduje samostatné propojení s lokální výrobou.')
    if stratified is not None or combined is not None:
        from . import penb_stratified_dhw
        penb_stratified_dhw.validate_configuration(c)
    heating=c.heating.model_copy(deep=True); water=c.hot_water.model_copy(deep=True)
    reference_heating_audit=None
    if reference:
        # Actual service factors never become reference boiler efficiencies.
        heating.seasonal_heat_pump=None;water.generator.seasonal_heat_pump=None
        heating.seasonal_gas_heating=None;water.generator.seasonal_gas_heating=None
        heating.kind='boiler';heating.carrier='gas';heating.performance=.92;heating.distribution_efficiency=.9;heating.emission_efficiency=.88
        heating.auxiliary_active_w*=.54
        water.generator.kind='boiler';water.generator.carrier='gas';water.generator.performance=.88
        heating.fuel_energy_basis=water.generator.fuel_energy_basis='net_calorific_value'
        heating.fuel_hhv_lhv_ratio=water.generator.fuel_hhv_lhv_ratio=None
        water.storage_loss_wh_l_day=7 if penb_fitout_heat_water.reference_storage_volume(c)<=400 else 5;water.pipe_loss_wh_m_day=150
        from .penb_seasonal_gas import reference_input
        own_aux,reference_heating_audit=reference_input(c,reference_purpose)
        if own_aux is not None:heating.auxiliary_input=own_aux
    heat=np.array([[max(0,h['zones'][z]['power_w'])/1000 for h in thermal['hourly']] for z in ids])
    cool=np.array([[max(0,-h['zones'][z]['power_w'])/1000 for h in thermal['hourly']] for z in ids])
    flow=np.array([services['zones'][z]['mechanical_flow_m3_h'] for z in ids])
    lights=np.array([services['zones'][z]['reference_lighting_kwh' if reference else 'lighting_kwh'] for z in ids])
    draws=np.array([services['zones'][z]['dhw_l'] for z in ids]) if water.enabled else np.zeros((nz,nh))
    fitout=penb_fitout_heat_water.calculate(c,ids,heat,draws,services,reference=reference)
    humidity=penb_fitout_humidity.calculate(c,thermal,services,reference=reference,reference_purpose=reference_purpose)
    if (fitout is not None or humidity is not None) and local_cold_context is not None:
        raise ValueError('Budoucí vytápění, TV a úprava vlhkosti vyžadují oddělení od zdrojově řízeného chlazení.')
    useful_water=draws*4.18*(water.hot_c-water.cold_c)/3600
    yearly_draw=useful_water.sum(axis=1);share=yearly_draw/yearly_draw.sum() if yearly_draw.sum()>0 else np.zeros(nz)
    # A declared non-circulating draw-only route loses heat only in a tapping
    # hour. Tank standing loss is independent of that pipe operating mode.
    pipe_active=(np.any(draws>0,axis=0) if water.pipe_loss_operation=='draw_hours' else np.ones(nh,dtype=bool))
    pipe_losses=pipe_active*water.pipe_length_m*water.pipe_loss_wh_m_day/24000 if water.enabled else np.zeros(nh)
    tank_losses=np.full(nh,water.storage_l*water.storage_loss_wh_l_day/24000) if water.enabled and stratified is None and combined is None else np.zeros(nh)
    losses=tank_losses+pipe_losses
    if water.enabled and yearly_draw.sum()==0 and np.any(losses):
        if fitout is None:share=np.full(nz,1/nz)
        else:
            owners=fitout['water_owners']
            share=owners/owners.sum()
    if water.local_loss_zone_id is not None:
        if water.local_loss_zone_id not in ids:
            raise ValueError('Zóna se zásobníkem a místním rozvodem není součástí budovy.')
        share = np.asarray([float(zid == water.local_loss_zone_id) for zid in ids])
    losses_zone=share[:,None]*losses
    dhw_to_generator=useful_water+losses_zone
    detailed_water=None
    if c.dhw_distribution is not None and not reference:
        # The explicit network REPLACES aggregate pipe loss, while retaining
        # the independently declared tank loss. Aggregate pipe parameters
        # remain only in the separately disclosed working reference route.
        losses=tank_losses
        losses_zone=share[:,None]*losses
        downstream=useful_water+losses_zone
        air={z:np.array([h['zones'][z]['air_temperature_c'] for h in thermal['hourly']]) for z in ids}
        detailed_water=penb_dhw_distribution.evaluate(c.dhw_distribution,downstream.sum(axis=0),air)
        weights=np.divide(downstream,downstream.sum(axis=0),out=np.broadcast_to(share[:,None],(nz,nh)).copy(),where=downstream.sum(axis=0)>0)
        if not np.any(share):weights[:]=1/nz
        dhw_to_generator=weights*detailed_water['series']['generator_required_kwh']
    fan=np.zeros((nz,nh));reference_fan_audit={}
    for i,z in enumerate(ids):
        meta=services['zones'][z]
        rated=max(flow[i])
        fan_design=fan_basis(c,z,reference=reference,purpose=reference_purpose)
        if fan_design is not None:
            if fan_design.fan_count!=meta['fan_count'] or np.any(flow[i]>fan_design.nominal_flow_m3_h+1e-10):
                raise ValueError('Referenční průtok nebo počet ventilátorů odporuje doloženým jmenovitým údajům; průtok se nesmí oříznout.')
            rated=fan_design.nominal_flow_m3_h
        passive_audit=thermal.get('passive_heat_recovery_audit',{}).get(z)
        if passive_audit is not None:penb_passive_heat_recovery.validate_service_ledger(passive_audit,meta,reference)
        for n,v in enumerate(flow[i]):
            power=per_fan_power_w(v,rated,meta['fan_sfp_ws_m3'],reference=reference or fan_design is not None)
            fan[i,n]=power*meta['fan_count']/1000
        if passive_audit is not None and not math.isclose(float(fan[i].sum()),passive_audit['fan_electricity_kwh'],rel_tol=1e-11,abs_tol=1e-10):
            raise ValueError('Tepelný a elektrický ventilátorový ledger nesouhlasí; energie VZT není uzavřená.')
        if reference:
            reference_fan_audit[z]=dict(purpose=reference_purpose,
                normalization_basis='source_declared_nominal_flow' if fan_design else 'legacy_profile_max_not_source_verified',
                nominal_flow_m3_h=float(rated),profile_peak_flow_m3_h=float(max(flow[i])),fan_count=meta['fan_count'],
                source_basis=fan_design.source_basis.model_dump(mode='json') if fan_design else None,
                flow_sha256=hashlib.sha256(json.dumps([float(v) for v in flow[i]],separators=(',',':'),allow_nan=False).encode()).hexdigest(),
                peak_flow_ratio=float(max(flow[i])/rated) if rated else None,
                peak_effective_sfp_ws_m3=(per_fan_power_w(float(max(flow[i])),rated,meta['fan_sfp_ws_m3'],reference=True)*3600/float(max(flow[i]))) if max(flow[i])>0 else None,
                annual_electricity_kwh=float(fan[i].sum()),physical_hourly_flow_changed=False,
                legal_source='Vyhláška264/2020 příloha1 odst.8/9, rovnice9/10; SFPmax1500Ws/m3 na jeden ventilátor',
                complete_method_verified=False)
    eer=COOLING_EER if reference else c.cooling_eer
    cd=COOLING_DISTRIBUTION_INSIDE if reference else c.cooling_distribution
    ce=COOLING_EMISSION if reference else c.cooling_emission
    emission_audit=None;emitter_input=None
    if heating_emission is None:
        generator_need=heat/(heating.distribution_efficiency*heating.emission_efficiency)
    else:
        from . import penb_emission_main
        if getattr(configuration,'heating_emissions_by_zone',None) is not None:
            from . import penb_emission_network
            port=penb_emission_network.service_input(thermal,configuration,heating_emission)
        else:port=penb_emission_main.service_input(thermal,configuration,heating_emission)
        if set(port['emitter_input_kwh'])!=set(ids):
            raise ValueError('Hodinový vstup sdílení neodpovídá úplnému inventáři zón.')
        emitter_input=np.array([port['emitter_input_kwh'][z] for z in ids],dtype=float)
        emission_audit=port['audit']
        generator_need=emitter_input/heating.distribution_efficiency
    distribution_aux=np.zeros(nh);distribution_recoverable={};circuit_details=[]
    if c.heating_circuits and not reference:
        # Explicit circuits replace the aggregate distribution factor and
        # common pump power, not the separate emission factor or generators.
        if heating.distribution_efficiency!=1 or heating.recoverable_distribution_fraction!=0 or heating.auxiliary_active_w!=0:
            raise ValueError('Výslovný rozvod by byl započten souhrnnými faktory nebo příkonem dvakrát.')
        air={z:np.array([h['zones'][z]['air_temperature_c'] for h in thermal['hourly']]) for z in ids}
        for circuit in c.heating_circuits:
            try:indices=[ids.index(z) for z in circuit.served_zone_ids]
            except ValueError:raise ValueError('Rozvod obsluhuje neznámou tepelnou zónu.')
            emitted=heat[indices]/heating.emission_efficiency if emitter_input is None else emitter_input[indices]
            total=emitted.sum(axis=0)
            d=penb_distribution.evaluate(circuit,total,air)
            shares=np.divide(emitted,total,out=np.full_like(emitted,1/len(indices)),where=total>0)
            generator_need[indices]=shares*d['series']['generator_required_kwh']
            distribution_aux+=d['series']['auxiliary_electricity_kwh']
            for z,values in d['recoverable'].items():
                distribution_recoverable.setdefault(z,np.zeros(nh));distribution_recoverable[z]+=values
            circuit_details.append(dict(id=circuit.id,method=circuit.method,served_zone_ids=circuit.served_zone_ids,
                operation_mode=circuit.operation_mode,nominal_emitter_input_kw=circuit.nominal_emitter_input_kw,
                source_basis=circuit.source_basis.model_dump(),pipes=d['pipes'],
                pump_source_basis=circuit.pump.source_basis.model_dump() if circuit.pump else None,
                annual_flows_kwh={k:float(v.sum()) for k,v in d['series'].items() if k.endswith('_kwh')},
                operating_hours=float(d['series']['operating_hours'].sum()),maximum_flow_m3_h=d['maximum_flow_m3_h'],
                maximum_load_fraction=d['maximum_load_fraction'],maximum_balance_error_kwh=d['maximum_balance_error_kwh'],
                implementation_sha256=penb_distribution.IMPLEMENTATION_SHA256,pump_calculation=d.get('pump_calculation'),
                quality_control=d['quality_control'],final_en15316_3_validated=False))
    local_ports=None
    renewable_ports=None
    if services.get('_renewable_hub_capture') and not reference:
        renewable_ports=dict(heating_required_by_zone_kwh={z:generator_need[i].tolist()for i,z in enumerate(ids)},
            dhw_required_by_zone_kwh={z:dhw_to_generator[i].tolist()for i,z in enumerate(ids)})
    if services.get('_renewable_hub_offsets') and not reference:
        from .penb_renewable_project import subtract_offsets
        generator_need,dhw_to_generator=subtract_offsets(
            services['_renewable_hub_offsets'],ids,generator_need,dhw_to_generator)
    if local_cold_context is not None:
        from . import penb_local_cold_main
        local_ports=penb_local_cold_main.service_ports(local_cold_context,configuration=c,
            thermal=thermal,services=services,heating_required_by_zone=generator_need,
            useful_cooling_by_zone=cool,reference=reference,reference_purpose=reference_purpose)
    shared=penb_shared_supply.evaluate(generator_need.sum(axis=0),dhw_to_generator.sum(axis=0),c.shared_heating_dhw_supply) if c.shared_heating_dhw_supply is not None and not reference else None
    supply=shared['heating'] if shared else heating_supply(generator_need.sum(axis=0),c.heating_supply) if c.heating_supply is not None and not reference else None
    if local_ports is not None and local_ports['heating_supply'] is not None:
        if supply is not None:raise ValueError('Local generation cannot silently replace another installed physical source budget.')
        supply=local_ports['heating_supply']
    dhw_supply=shared['dhw'] if shared else None
    dedicated_water=penb_shared_supply.evaluate(np.zeros(nh),dhw_to_generator.sum(axis=0),c.dedicated_dhw_supply) if c.dedicated_dhw_supply is not None and not reference else None
    if dedicated_water is not None:dhw_supply=dedicated_water['dhw']
    if stratified is not None:
        dhw_supply = penb_stratified_dhw.service_supply(stratified, dhw_to_generator.sum(axis=0),
            distribution=detailed_water)
    if combined is not None:
        supply,dhw_supply,combined_book = penb_stratified_dhw.combined_service_supply(
            combined,generator_need.sum(axis=0),dhw_to_generator.sum(axis=0),distribution=detailed_water)
    seasonal_audit={}
    heating_performance=heating.performance
    water_performance=water.generator.performance
    if heating.seasonal_heat_pump is not None:
        heating_performance=heating.seasonal_heat_pump.heating.factor()
        r=penb_heat_pump_seasonal.evaluate(heating.seasonal_heat_pump,generator_need.sum(axis=0),service='heating')
        seasonal_audit['heating']={k:v for k,v in r.items() if not isinstance(v,np.ndarray)}
    if water.enabled and water.generator.seasonal_heat_pump is not None:
        water_performance=water.generator.seasonal_heat_pump.dhw.factor()
    heat_delivery=generator_need/heating_performance
    heating_fuel_audit=None
    if supply is None and heating.kind=='boiler':
        heat_delivery,heating_fuel_audit=penb_fuel_basis.to_net(heat_delivery,heating.fuel_energy_basis,heating.fuel_hhv_lhv_ratio)
    heat_share=np.divide(generator_need,generator_need.sum(axis=0),out=np.zeros_like(generator_need),where=generator_need.sum(axis=0)>0)
    if supply is not None:heat_delivery=heat_share*supply['generator_input']
    if supply is not None and 'generator_input_by_zone'in supply:
        owned=supply['generator_input_by_zone']
        if set(owned)!=set(ids):raise ValueError('Source-owned generation inputs must cover exactly the current thermal zones.')
        own_values=np.array([owned[z]for z in ids],dtype=float)
        if own_values.shape!=(nz,nh)or not np.isfinite(own_values).all()or np.any(own_values<0)or np.max(abs(own_values.sum(axis=0)-supply['generator_input']))>1e-8:
            raise ValueError('Source-owned zonal generation inputs do not conserve the common physical fuel book.')
        heat_delivery=own_values
    cool_delivery=replace_cooling_delivery(cool/(eer*cd*ce),cool,ids,c)
    if local_ports is not None and local_ports['cooling_electricity_by_zone'] is not None:
        reject_duplicate_cooling(c)
        cool_delivery=np.asarray(local_ports['cooling_electricity_by_zone'],dtype=float)
    for i,z in enumerate(ids):
        if reference and services['zones'][z]['residential']:cool_delivery[i]=0.
    frost_power=services.get('cold_store_floor_power')
    frost_auxiliary_kwh=0.
    if frost_power is not None:
        role=reference_purpose if reference else 'actual'
        if (role is None or frost_power['role']!=role or not thermal.get('input_sha256')
                or frost_power['thermal_input_sha256']!=thermal['input_sha256']):
            raise ValueError('Zaúčtování ochrany podlahy neodpovídá tepelné vstupní roli nebo otisku.')
        loads=frost_power['cooling_auxiliary_by_zone_kwh']
        outside=np.asarray(frost_power['shared_non_epb_kwh'],dtype=float)
        if (set(loads)-set(ids) or outside.shape!=(nh,) or not np.isfinite(outside).all() or np.any(outside<0)):
            raise ValueError('Neplatný hodinový vstup ochrany podlahy.')
        for zid,values in loads.items():
            values=np.asarray(values,dtype=float)
            if (services['zones'][zid]['residential'] or values.shape!=(nh,)
                    or not np.isfinite(values).all() or np.any(values<0)):
                raise ValueError('Pomocná elektřina ochrany vyžaduje neobytnou chlazenou zónu a 8 760 platných hodnot.')
            cool_delivery[ids.index(zid)]+=values
            frost_auxiliary_kwh+=float(values.sum())
        if np.any(outside) and not reference:
            if c.pv.capacity_kwp and c.pv.normative_production is None:
                raise ValueError('Společná elektřina technologie a FVE vyžaduje rozdělení s předností hodnocených služeb.')
            services=dict(services,other_electricity_kwh=np.asarray(services['other_electricity_kwh'])+outside)
    operation_heat=heat if emitter_input is None else emitter_input
    heat_active=np.any(operation_heat>1e-9,axis=0)
    auxiliary_heating=heat_active*heating.auxiliary_active_w/1000+distribution_aux
    auxiliary_audit={}
    if heating.auxiliary_input is not None:
        values,auxiliary_audit['heating']=penb_auxiliary.evaluate(heating.auxiliary_input,operation_heat.sum(axis=0),reference=reference)
        auxiliary_heating=values+distribution_aux
    if reference and c.heating_circuits:
        # Preserve the installed pump design powers in the existing working
        # Czech reference rule; never turn them into zero because the actual
        # common auxiliary field is correctly disabled. Full reference
        # operating/control choices remain a separately disclosed gap.
        auxiliary_heating+=heat_active*.54*sum(circuit.pump.design_electric_kw for circuit in c.heating_circuits if circuit.pump is not None)
    if supply is not None:auxiliary_heating=auxiliary_heating+supply['auxiliary']
    auxiliary_dhw=np.any(dhw_to_generator>1e-9,axis=0)*water.generator.auxiliary_active_w/1000 if water.enabled else np.zeros(nh)
    if water.enabled and water.generator.auxiliary_input is not None:
        auxiliary_dhw,auxiliary_audit['dhw']=penb_auxiliary.evaluate(water.generator.auxiliary_input,dhw_to_generator.sum(axis=0),reference=reference)
    shared_dhw, circulation_auxiliary = penb_fitout_heat_water.shared_dhw_account(
        c,services,ids,draws,dhw_to_generator.sum(axis=0),reference=reference)
    auxiliary_dhw += circulation_auxiliary
    if detailed_water is not None:auxiliary_dhw+=detailed_water['series']['auxiliary_electricity_kwh']
    if dhw_supply is not None:auxiliary_dhw+=dhw_supply['auxiliary']
    if fitout is not None:
        auxiliary_heating+=fitout['auxiliary']['heating']
        auxiliary_dhw+=fitout['auxiliary']['dhw']
    auxiliary=auxiliary_heating+auxiliary_dhw
    electric_load=lights.sum(axis=0)+fan.sum(axis=0)+cool_delivery.sum(axis=0)+auxiliary
    if supply is not None:electric_load+=supply['carriers'].get('electricity',np.zeros(nh))
    elif heating.carrier=='electricity':electric_load+=heat_delivery.sum(axis=0)
    # PV immersion displaces generator heat, so electric DHW would itself
    # couple dispatch to the load; fail rather than apply an inconsistent loop.
    if water.enabled and water.generator.carrier=='electricity' and c.pv.immersion_kw and not reference:
        raise ValueError('Elektrický zdroj TV s přebytkovým předehřevem vyžaduje samostatné propojené řízení; tento souběh zatím nelze vyhodnotit.')
    if dhw_supply is not None:electric_load+=dhw_supply['carriers'].get('electricity',np.zeros(nh))
    elif water.enabled and water.generator.carrier=='electricity':electric_load+=dhw_to_generator.sum(axis=0)/water_performance
    if fitout is not None:
        electric_load+=sum(row.get('electricity',0.) for row in fitout['carriers'].values())
    if humidity is not None:
        electric_load+=humidity['carriers'].get('electricity',0.)
    other=np.array(services['other_electricity_kwh'])
    pv=c.pv.model_copy(deep=True)
    if reference:pv.capacity_kwp=0;pv.battery_kwh=0;pv.immersion_kw=0;pv.normative_production=None;pv.accounting_evidence=None;pv.grid_export_evidence=None;pv.battery_subsystem=None;pv.thermal_preheater=None
    dispatch=photovoltaic_dispatch(electric_load,other,useful_water.sum(axis=0),services['pv_irradiation_w_m2'],pv,array_inputs=services.get('pv_array_planes'))
    preheat=np.array([r['preheat_delivered_kwh'] for r in dispatch['hourly']])
    for n in range(nh):
        if useful_water[:,n].sum()>0:dhw_to_generator[:,n]-=preheat[n]*useful_water[:,n]/useful_water[:,n].sum()
    dhw_delivery=dhw_to_generator/water_performance if water.enabled else np.zeros((nz,nh))
    if water.enabled and water.generator.seasonal_heat_pump is not None:
        r=penb_heat_pump_seasonal.evaluate(water.generator.seasonal_heat_pump,dhw_to_generator.sum(axis=0),service='dhw')
        seasonal_audit['dhw']={k:v for k,v in r.items() if not isinstance(v,np.ndarray)}
    water_fuel_audit=None
    if dhw_supply is None and water.generator.kind=='boiler':
        dhw_delivery,water_fuel_audit=penb_fuel_basis.to_net(dhw_delivery,water.generator.fuel_energy_basis,water.generator.fuel_hhv_lhv_ratio)
    if dhw_supply is not None:
        dhw_share=np.divide(dhw_to_generator,dhw_to_generator.sum(axis=0),out=np.zeros_like(dhw_to_generator),where=dhw_to_generator.sum(axis=0)>0)
        dhw_delivery=dhw_share*dhw_supply['generator_input']
    # §4: auxiliary electricity belongs to its served purpose. Keep a separate
    # non-additive diagnostic, never count it a second time in the total.
    keys=sorted(set([*(supply['carriers'] if supply is not None else [heating.carrier]),*(dhw_supply['carriers'] if dhw_supply is not None else [water.generator.carrier]),'electricity','onsite_solar','ambient']))
    if fitout is not None:
        keys=sorted(set(keys).union(*(row.keys() for row in fitout['carriers'].values())))
    if humidity is not None:
        keys=sorted(set(keys)|humidity['carriers'].keys())
    ledger={k:{u:np.zeros(nh) for u in USES} for k in keys}
    if supply is not None:
        for carrier,values in supply['carriers'].items():ledger[carrier]['heating']+=values
        ledger['ambient']['heating']+=supply['ambient']
    else:ledger[heating.carrier]['heating']+=heat_delivery.sum(axis=0)
    if dhw_supply is not None:
        for carrier,values in dhw_supply['carriers'].items():ledger[carrier]['dhw']+=values
        ledger['ambient']['dhw']+=dhw_supply['ambient']
    else:ledger[water.generator.carrier]['dhw']+=dhw_delivery.sum(axis=0)
    if fitout is not None:
        for service,row in fitout['carriers'].items():
            for carrier,values in row.items():
                ledger[carrier][service]+=values
    ledger['electricity']['heating']+=auxiliary_heating
    ledger['electricity']['dhw']+=auxiliary_dhw
    ledger['electricity']['cooling']+=cool_delivery.sum(axis=0)
    ledger['electricity']['ventilation']+=fan.sum(axis=0)
    ledger['electricity']['lighting']+=lights.sum(axis=0)
    if humidity is not None:
        for carrier,values in humidity['carriers'].items():
            ledger[carrier]['humidity']+=values
    if supply is None and heating.kind=='heat_pump':ledger['ambient']['heating']+=generator_need.sum(axis=0)-heat_delivery.sum(axis=0)
    if dhw_supply is None and water.generator.kind=='heat_pump':ledger['ambient']['dhw']+=dhw_to_generator.sum(axis=0)-dhw_delivery.sum(axis=0)
    pv_accounting=None
    grid_export_accounting=None
    battery_accounting=None
    if renewable_ports is not None:
        renewable_ports['before_PV_carrier_end_uses_kwh']={k:{u:v.tolist()for u,v in row.items()}for k,row in ledger.items()}
    if (pv.accounting_evidence is not None or pv.grid_export_evidence is not None) and pv.battery_subsystem is None:
        # Preserve the actual pre-PV service/carrier operands. Fresh acceptance
        # later binds these arrays to the generation, physical services and
        # post-PV results; the source-valued evidence is not an approval flag.
        if pv.grid_export_evidence is not None:
            from . import penb_pv_export_project
            allocation_evidence=penb_pv_export_project.waiver_evidence(pv.grid_export_evidence)
        else:allocation_evidence=pv.accounting_evidence
        request=penb_pv_accounting.Request(method=allocation_evidence.method,
            source_basis=allocation_evidence.source_basis,
            epb_electricity_kwh={u:v.tolist() for u,v in ledger['electricity'].items()},
            non_epb_electricity_kwh=other.tolist(),
            pv_net_production_kwh=[r['pv_kwh'] for r in dispatch['hourly']],
            other_carriers_kwh={k:{u:v.tolist() for u,v in row.items()} for k,row in ledger.items() if k not in ['electricity','onsite_solar']})
        calculated=penb_pv_accounting.calculate(request)
        pv_accounting=dict(input=request.model_dump(mode='json'),calculation=calculated,
            input_stage='Actual source and service demands before PV allocation, not annual imports fitted back into an hourly profile',
            upstream_service_methods_accepted_by_this_record=False,source_evidence=allocation_evidence.model_dump(mode='json'))
    if pv.battery_subsystem is not None:
        from . import penb_battery_book
        battery_request=penb_battery_book.Request(method=penb_battery_book.METHOD,spec=pv.battery_subsystem,
            physical=penb_battery_book.physical_request(pv.battery_subsystem,
                epb_electricity_kwh={u:v.tolist() for u,v in ledger['electricity'].items()},
                non_epb_electricity_kwh=other.tolist(),pv_net_production_kwh=[r['pv_kwh'] for r in dispatch['hourly']],
                other_carriers_kwh={k:{u:v.tolist() for u,v in row.items()} for k,row in ledger.items() if k not in ['electricity','onsite_solar']}))
        battery_result=penb_battery_book.calculate(battery_request)
        battery_accounting=dict(input=battery_request.model_dump(mode='json'),calculation=battery_result,
            upstream_service_methods_accepted_by_this_record=False)
        # These are allocated subsystem inputs, including deferred stock and
        # loss. Never use them as this hour's physical PV generation/charge.
        for carrier in ['electricity','onsite_solar']:
            ledger[carrier]={u:np.asarray(v) for u,v in battery_result['allocated_carrier_end_uses_kwh'][carrier].items()}
    else:
        pv_regulated=np.array([r['onsite_regulated_kwh'] for r in dispatch['hourly']])
        for use,values in ledger['electricity'].items():
            if pv.normative_production is not None:
                # Divide once before multiplying each end use. When all demand is
                # covered, share==1 exactly: (value*load)/load could otherwise
                # round above value and create a tiny negative grid-carrier row.
                share=np.divide(pv_regulated,electric_load,out=np.zeros(nh),where=electric_load>0)
                if np.any((share<0)|(share>1)):raise ArithmeticError('Podíl FVE musí být fyzicky mezi0a1.')
                onsite=values*share
            else:
                onsite=np.divide(values*pv_regulated,electric_load,out=np.zeros(nh),where=electric_load>0)
            ledger['onsite_solar'][use]+=onsite
            ledger['electricity'][use]-=onsite
    immersion=np.array([r['immersion_kwh'] for r in dispatch['hourly']])
    ledger['onsite_solar']['dhw']+=immersion
    carriers={k:sum(row.values()) for k,row in ledger.items()}
    actual_uses={u:sum(row[u] for row in ledger.values()) for u in USES}
    if set(carriers)-set(CZ_NREN):raise ValueError('Chybí faktor primární energie použitého energonositele.')
    no_local_electricity_branch=not any([pv.capacity_kwp,pv.battery_kwh,pv.immersion_kw,pv.export_credit])
    selected_pv_no_export_branch=pv.normative_production is not None
    if no_local_electricity_branch or selected_pv_no_export_branch:
        weighting=penb_iso52000.weighted_ledger(ledger,{k:CZ_NREN[k] for k in ledger})
        primary_ledger=weighting['weighted_matrix']
        raw_primary=weighting['series']['weighted_delivered_kwh']
        credit=weighting['series']['weighted_exported_kwh']
        primary=weighting['series']['weighted_net_kwh']
        accounting=dict(status=('selected_method6_PV_no_storage_no_export_benefit' if selected_pv_no_export_branch else 'selected_no_export_carrier_weighting'),
            weighted_result_used_in_primary_indicator=True,
            source_review=weighting['source_review'],annual=weighting['annual'],
            interval_audit=weighting['audit'],
            factors={k:CZ_NREN[k] for k in ledger},factor_policy='Existing selected Czech nonrenewable factors, not informative ISO Annex B defaults.',
            fuel_energy_basis='net_calorific_value_after_generator_conversion',
            whole_PENB_or_system_method_accepted=False)
        if selected_pv_no_export_branch:
            accounting.update(production_source_review=penb_pv15316.source_review(),
                EPB_priority_allocation=True,non_EPB_load_not_in_PENB_delivered_index=True,
                export_benefit_applied=False,export_step_A_factor=0.,
                note='PV has zero selected nonrenewable production input; exported electricity gets no substitution benefit. Physical grid export stays reported.')
        if battery_accounting is not None:
            accounting.update(status='selected_PV_declared_cyclic_battery_subsystem_input_book',
                battery_loss_in_delivered_input=True,source_battery_review=penb_battery_book.SOURCE_REVIEW,
                allocated_solar_is_not_same_hour_production=True,CSN_SOC_equation_claimed=False)
            if float(np.max(abs(primary-np.asarray(battery_result['hourly_nonrenewable_primary_kwh']))))>1e-8:
                raise ArithmeticError('Bateriová kniha a vážení ISO52000 nemají totožnou primární energii.')
        if pv_accounting is not None:
            expected=np.array(pv_accounting['calculation']['series']['nonrenewable_primary_kwh'])
            if float(np.max(abs(primary-expected)))>1e-8:
                raise ArithmeticError('Samostatná hodinová bilance FVE se neshoduje s časově váženou knihou ISO52000.')
            pv_accounting['current_ISO52000_primary_series_checked']=True
    else:
        # Retain explicitly research PV/storage behaviour until its own
        # generation, national selection and system-boundary input are bound.
        # The independent ISO hourly PV/wind accounting component does not
        # turn this legacy dispatch/credit proxy into an accepted PENB model.
        primary_ledger={k:{u:v*CZ_NREN[k] for u,v in row.items()} for k,row in ledger.items()}
        raw_primary=sum(values*CZ_NREN[key] for key,values in carriers.items())
        credit=np.array([r['export_kwh'] for r in dispatch['hourly']])*CZ_NREN['electricity'] if pv.export_credit else np.zeros(nh)
        primary=raw_primary-credit
        accounting=dict(status='working_PV_storage_or_export_proxy_not_ISO_verified',
            weighted_result_used_in_primary_indicator=False,source_review=penb_iso52000.source_review(),
            remaining='Bind selected EPB/non-EPB allocation, both export steps, production and storage methods and Czech eligibility before normative use.',
            whole_PENB_or_system_method_accepted=False)
    if pv.grid_export_evidence is not None:
        from . import penb_pv_export
        export_request=penb_pv_export.Request(method=penb_pv_export.METHOD,
            assessment_role='actual',benefit_selection='claim_actual_grid_export_only',
            physical=request,evidence=pv.grid_export_evidence)
        export_result=penb_pv_export.calculate(export_request)
        grid_weighting=penb_iso52000.weighted_ledger(ledger,{k:CZ_NREN[k] for k in ledger},
            exported={'public_grid':export_result['series']['grid_export_kwh']},
            export_step_a_factors={'public_grid':0.},
            export_step_b_factors={'public_grid':2.1},k_exp=1.)
        credit=grid_weighting['series']['weighted_exported_kwh']
        primary=grid_weighting['series']['weighted_net_kwh']
        if float(np.max(abs(credit-np.asarray(export_result['series']['grid_export_benefit_kwh']))))>1e-8:
            raise ArithmeticError('Samostatný zápočet skutečného přetoku nesouhlasí s ISO52000 Eq20.')
        if float(np.max(abs(raw_primary-credit-primary)))>1e-8:
            raise ArithmeticError('Samostatný skutečný přetok nesouhlasí s hrubou knihou primární energie.')
        grid_export_accounting=dict(input=export_request.model_dump(mode='json'),
            calculation=export_result,upstream_service_methods_accepted_by_this_record=False)
        accounting.update(status='selected_method6_PV_actual_grid_export_only_benefit',
            export_benefit_applied=True,export_source_flow='actual_public_grid_export',
            source_export_review=penb_pv_export.SOURCE_REVIEW,
            annual=grid_weighting['annual'],interval_audit=grid_weighting['audit'],
            onsite_non_epb_optional_benefit_claimed=False,
            gross_weighting_preserved_before_separate_export_credit=True)
    accounting['carrier_roles_in_existing_PENB_ledger']={k:('onsite_solar' if k=='onsite_solar' else 'environmental_heat' if k=='ambient' else 'grid_electricity' if k=='electricity' else 'fuel_or_heat_input') for k in ledger}
    accounting['national_delivered_index_is_not_automatically_grid_import']=True
    delivery=sum(carriers.values());uses_sum=sum(actual_uses.values())
    maximum=float(np.max(np.abs(delivery-uses_sum)))
    if maximum>1e-8:raise ArithmeticError('Dodané energie podle systémů a energonositelů se neshodují.')
    recover=(heat*(1/heating.emission_efficiency/heating.distribution_efficiency-1/heating.emission_efficiency)*heating.recoverable_distribution_fraction
        if emitter_input is None else (emitter_input/heating.distribution_efficiency-emitter_input)*heating.recoverable_distribution_fraction)
    penb_fitout_heat_water.dhw_room_recovery(recover,ids,water,losses_zone,shared_dhw,tank_losses,pipe_losses,
        detailed=detailed_water is not None)
    if fitout is not None:
        recover+=fitout['recovery']
    if local_ports is not None:
        for zid,values in local_ports['room_recovery_by_zone'].items():
            if zid not in ids:raise ValueError('Cold-storage room heat names an absent physical zone.')
            recover[ids.index(zid)]+=np.asarray(values,dtype=float)
    for z,values in distribution_recoverable.items():
        if z not in ids:raise ValueError('Využitelné ztráty rozvodu odkazují na neznámou tepelnou zónu.')
        recover[ids.index(z)]+=values
    if detailed_water is not None:
        for z,values in detailed_water['recoverable'].items():
            if z not in ids:raise ValueError('Vratné teplo TV odkazuje na neznámou zónu.')
            recover[ids.index(z)]+=values
    for service_supply in [supply,dhw_supply]:
        if service_supply is None:continue
        for z,values in service_supply['recoverable'].items():
            if z not in ids:raise ValueError('Využitelné ztráty kotle odkazují na neznámou tepelnou zónu.')
            recover[ids.index(z)]+=values
    zone_delivered=heat_share*supply['delivered'] if supply is not None else generator_need if heating.kind=='heat_pump' else heat_delivery
    if supply is not None and 'delivered_by_zone'in supply:
        owned=supply['delivered_by_zone']
        if set(owned)!=set(ids):raise ValueError('Source-owned delivered energy must cover exactly the current thermal zones.')
        own_values=np.array([owned[z]for z in ids],dtype=float)
        if own_values.shape!=(nz,nh)or not np.isfinite(own_values).all()or np.any(own_values<0)or np.max(abs(own_values.sum(axis=0)-supply['delivered']))>1e-8:
            raise ValueError('Source-owned zonal delivered energy does not conserve the common physical energy book.')
        zone_delivered=own_values
    by_zone={z:dict(heating_generator_input_kwh=float(heat_delivery[i].sum()),dhw_generator_input_kwh=float(dhw_delivery[i].sum()),
        heating_kwh=float(zone_delivered[i].sum()),
        cooling_kwh=float(cool_delivery[i].sum()),residential=services['zones'][z]['residential']) for i,z in enumerate(ids)}
    if fitout is not None:
        for zid,rows in fitout['audit'].items():
            for service,row in rows.items():
                by_zone[zid][service+'_generator_input_kwh']+=row['generator_input_kwh']
            if 'heating' in rows:
                by_zone[zid]['heating_kwh']+=rows['heating']['generator_input_kwh']
    # Table 4 weights reference fuel and auxiliary electricity separately;
    # unlike classification, this vector intentionally excludes pumps from H/W.
    reference_accounting={k:float(v.sum()) for k,v in actual_uses.items()}
    reference_accounting['heating']-=float(auxiliary_heating.sum())
    reference_accounting['dhw']-=float(auxiliary_dhw.sum())
    reference_accounting['auxiliary']=float(auxiliary.sum())
    if frost_power is not None:
        reference_accounting['cooling']-=frost_auxiliary_kwh
        reference_accounting['auxiliary']+=frost_auxiliary_kwh
    months=[];start=0
    from .penb_hourly import MONTH_HOURS
    for month,n in enumerate(MONTH_HOURS,1):
        end=start+n
        months.append(dict(month=month,delivered_kwh=float(delivery[start:end].sum()),nonrenewable_primary_kwh=float(primary[start:end].sum()),
            end_uses={k:float(v[start:end].sum()) for k,v in actual_uses.items()},carriers={k:float(v[start:end].sum()) for k,v in carriers.items()},
            carrier_end_uses_kwh={k:{u:float(v[start:end].sum()) for u,v in row.items()} for k,row in ledger.items()}));start=end
    hourly=[dict(hour_of_year=i+1,delivered_kwh=float(delivery[i]),nonrenewable_primary_kwh=float(primary[i]),
        **{k+'_kwh':float(v[i]) for k,v in actual_uses.items()},**dispatch['hourly'][i]) for i in range(nh)]
    if heating_emission is not None:
        for i,row in enumerate(hourly):
            source=heating_emission['emission']['hourly'][i]
            if 'adjusted_M2_output_kwh' in source:
                row.update(heating_original_M2_output_kwh=source['original_M2_output_kwh'],
                    heating_adjusted_M2_output_kwh=source['adjusted_M2_output_kwh'],
                    heating_emission_input_kwh=source['required_emission_input_kwh'],
                    heating_emission_loss_kwh=source['emission_loss_kwh'],
                    heating_embedded_loss_kwh=source['embedded_loss_kwh'])
            else:
                row.update(heating_original_M2_output_kwh=source['original_M2_output_kwh'],
                    heating_emission_input_kwh=source['required_emission_input_kwh'],
                    heating_emission_loss_kwh=source['emission_loss_kwh'],
                    heating_embedded_loss_kwh=source['embedded_loss_kwh'],
                    heating_monthly_allocated_input_kwh=source['required_emission_input_kwh'])
    return dict(annual_delivered_kwh=float(delivery.sum()),annual_nonrenewable_primary_kwh=float(primary.sum()),
        **(dict(local_cold_source_ports=local_ports['audit']) if local_ports is not None else {}),
        **(dict(fitout_heat_water_by_zone=fitout['audit']) if fitout is not None else {}),
        **(dict(shared_detailed_dhw=shared_dhw) if shared_dhw is not None else {}),
        **(dict(fitout_humidity_by_zone=humidity['audit']) if humidity is not None else {}),
        **(dict(cold_store_floor_energy_accounting=dict(role=frost_power['role'],
            thermal_input_sha256=frost_power['thermal_input_sha256'],floors=frost_power['floors'],
            cooling_auxiliary_kwh=frost_auxiliary_kwh,shared_non_epb_kwh=float(outside.sum()) if not reference else 0.))
            if frost_power is not None else {}),
        annual_primary_before_export_kwh=float(raw_primary.sum()),export_credit_kwh=float(credit.sum()),
        **(dict(reference_DHW_hourly_carriers_kwh={k:row['dhw'].tolist()for k,row in ledger.items()})
            if reference and services.get('_independent_reference_water') else {}),
        **(dict(renewable_source_ports=renewable_ports)if renewable_ports is not None else {}),
        end_uses={k:float(v.sum()) for k,v in actual_uses.items()},carriers={k:float(v.sum()) for k,v in carriers.items()},
        **(dict(hourly_carriers_kwh={k:v.tolist() for k,v in carriers.items()})
            if include_hourly_carriers else {}),
        carrier_end_uses_kwh={k:{u:float(v.sum()) for u,v in row.items()} for k,row in ledger.items()},
        primary_carrier_end_uses_kwh={k:{u:float(v.sum()) for u,v in row.items()} for k,row in primary_ledger.items()},
        iso52000_accounting_audit=accounting,
        **(dict(photovoltaic_accounting=pv_accounting) if pv_accounting is not None else {}),
        **(dict(photovoltaic_battery_subsystem=battery_accounting) if battery_accounting is not None else {}),
        **(dict(photovoltaic_grid_export=grid_export_accounting,
            net_primary_carrier_end_uses_kwh=penb_pv_export_project.net_annual_service_book(
                primary_ledger,float(primary.sum()))) if grid_export_accounting is not None else {}),
        auxiliary_by_end_use_kwh=dict(heating=float(auxiliary_heating.sum()),dhw=float(auxiliary_dhw.sum()),
            **(dict(cooling=frost_auxiliary_kwh) if frost_power is not None else {})),
        auxiliary_input_audit=auxiliary_audit,
        **(dict(reference_heating_input_audit=reference_heating_audit) if reference_heating_audit is not None else {}),
        seasonal_heat_pump_audit=seasonal_audit,reference_ventilation_fan_audit=reference_fan_audit,
        **(dict(heating_emission_audit=emission_audit) if emission_audit is not None else {}),
        fuel_energy_output_basis='net_calorific_value',
        aggregate_fuel_basis_audit=dict(heating=heating_fuel_audit,dhw=water_fuel_audit),
        **(dict(stratified_dhw_store=dhw_supply['physical_book'],
            stratified_dhw_unallocated_generator_input_kwh=float(
                dhw_supply['generator_input'][dhw_to_generator.sum(axis=0)==0].sum()))
            if stratified is not None else {}),
        **(dict(combined_stratified_store=combined_book) if combined_book is not None else {}),
        dhw_aggregate_loss_audit=dict(pipe_loss_operation=water.pipe_loss_operation,
            pipe_operating_hours=int(pipe_active.sum()) if water.enabled else 0,
            annual_pipe_loss_kwh=float(pipe_losses.sum()) if detailed_water is None else None,
            annual_tank_loss_kwh=float(tank_losses.sum()),
            aggregate_pipe_replaced_by_detailed_network=detailed_water is not None,
            source_basis=water.pipe_loss_basis.model_dump(mode='json') if water.pipe_loss_basis else None),
        auxiliary_accounting=('Included once in its served end use; auxiliary is a non-additive breakdown.' if frost_power is not None
            else 'Included once in the served heating/DHW end use; auxiliary is a non-additive breakdown.'),
        reference_primary_accounting_kwh=reference_accounting,carrier_factors={k:CZ_NREN[k] for k in carriers},
        monthly=months,zones=by_zone,hourly=hourly,recoverable_zone_kwh={z:recover[i].tolist() for i,z in enumerate(ids)},
        storage={k:v for k,v in dispatch.items() if k!='hourly'},maximum_carrier_use_balance_error_kwh=maximum,
        methodology='Explicit hourly source allocation; declared factors or EN15316-4-1 efficiency-point boilers; optional selected supplied-CSN-EN15316-3 pipe equations, actual pump curves and explicit DHW circulation/stubs with separate quality reporting; hourly service loads and conservative PV-only storage dispatch',
        heating_unallocated_standby_input_kwh=float(supply['generator_input'][generator_need.sum(axis=0)==0].sum()) if supply is not None else 0.,
        heating_circuits=circuit_details,
        dhw_distribution=(dict(**{k:v for k,v in detailed_water.items() if k not in ['series','recoverable']},
            annual_flows_kwh={k:float(v.sum()) for k,v in detailed_water['series'].items()},
            reference_method='Separate existing aggregate working reference; national reference distribution still unverified') if detailed_water is not None else None),
        standby_allocation='Fuel without building heating demand remains an explicit plant standby quantity, not an invented room heating demand.',
        shared_heating_dhw_dispatch=shared['audit'] if shared else None,
        dhw_source_dispatch=dict(sources=dhw_supply['sources'],maximum_balance_error_kwh=dhw_supply['maximum_balance_error_kwh'],
            scope='Stratified DHW Method A' if stratified is not None else 'Shared plant service share' if shared else 'Dedicated DHW generation with explicit performance and time budget') if dhw_supply is not None and combined is None else None,
        heating_source_dispatch=(dict(mode=supply.get('dispatch_mode') or ('shared_'+c.shared_heating_dhw_supply.service_priority if shared else c.heating_supply.dispatch),sources=supply['sources'],
            maximum_balance_error_kwh=supply['maximum_balance_error_kwh'],maximum_unmet_kwh=supply['maximum_unmet_kwh'],
            scope='EN15316-1 dedicated allocation; optional efficiency-point boiler or bounded EN15316-4-2 continuous electric modulation; other sources use declared performance, full Czech equipment acceptance remains open') if supply is not None and combined is None else None),
        verification_gaps=[
            'Úplné TZB podle všech příslušných částí EN 15316 nebylo možné ověřit, protože dílčí kotel a výslovné rozvody ještě nepokrývají všechny zdroje, sdílení, finální české ověření distribuce a souběh služeb.',
            'Započtení baterie a přebytkového předehřevu do platného PENB nebylo možné potvrdit, protože jejich řízení a české normové alokační volby nejsou doložené.'])
