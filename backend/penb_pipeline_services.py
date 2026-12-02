"""Selected cooling injection before the closed carrier and PV accounting.

The no-profile route delegates to the original function without changing its
bytes or default operands. The opt-in body retains that accounting verbatim
except for replacing cool_delivery before any electricity/PV allocation.
"""
from copy import deepcopy
from .penb_systems import *
from . import penb_systems as closed
from . import penb_pipeline_technologies as technologies
from .penb_reference_hvac import COOLING_EER, COOLING_DISTRIBUTION_INSIDE, COOLING_EMISSION


def recalculate_bound(configuration,compiled,case,*,reference=False,purpose=None):
    """Reproduce a selected source book from server-bound original operands."""
    from . import penb_local_cold_main
    if any(compiled.get('pipeline_active_systems',{}).get(k) for k in ('local_generation','cold_storage','local_generation_network')):
        return penb_local_cold_main.recalculate_bound(configuration,compiled,case,
            reference=reference,purpose=purpose)
    role=purpose if reference else 'actual'
    if role in (set(compiled.get('pipeline_active_systems',{}).get('ahu',{})) |
                set(compiled.get('pipeline_active_systems',{}).get('chp',{}))):
        from .penb_active_systems import ActiveSystems
        from . import penb_active_composition as composition
        active=ActiveSystems.model_validate(compiled['pipeline_active_systems'])
        services=compiled['pipeline_active_original_services']
        composition.validate_origin(active,configuration,dict(compiled,services=services),role,compiled['actual'])
        physical=case['physical_input'];cooling=None;origin=None
        if role in compiled.get('pipeline_cooling_profiles',{}):
            profile=technologies.AnnualCooling.model_validate(compiled['pipeline_cooling_profiles'][role])
            original_sha=composition.physical_sha(compiled['actual'])
            if (profile.role!=role or profile.physical_input_sha256!=original_sha
                    or profile.services_sha256!=technologies.network.digest(services)):
                raise ValueError('The separately sourced room cooling profile changed at the active-system boundary.')
            raw=profile.model_dump(mode='json');raw['physical_input_sha256']=composition.physical_sha(physical)
            cooling=technologies.AnnualCooling.model_validate(raw)
            origin=dict(source_profile_sha256=technologies.network.digest(profile.model_dump(mode='json')),
                original_physical_input_sha256=original_sha,services_sha256=profile.services_sha256,
                current_physical_input_sha256=cooling.physical_input_sha256,
                rebinding='Only server-derived active-supply/internal-gain physical input hash; declared source operands unchanged.')
        fresh_ahu=composition.predict_ahu(active,configuration,services,physical,case['thermal'],role)
        from . import penb_solar_shared_reference, penb_solar_thermal_main
        solar = compiled.get('pipeline_solar_thermal')
        solar_context = penb_solar_thermal_main.context(configuration, solar) if solar is not None and not reference else None
        reference_store = penb_solar_shared_reference.selected(compiled) if reference else None
        result=calculate(case['thermal'],services,configuration,case=physical,cooling=cooling,
            reference=reference,reference_purpose=purpose,active_systems=active,ahu_result=fresh_ahu,
            solar_context=solar_context,reference_solar_system=reference_store,
            heating_emission=case.get('heating_emission_pair') if not reference else None)
        if origin is not None:result['selected_cooling_fixed_point_binding']=origin
        return result
    profile=technologies.AnnualCooling.model_validate(compiled['pipeline_cooling_profiles'][role])
    services=compiled['pipeline_cooling_original_services']
    if reference:
        original_sha=compiled.get('pipeline_cooling_original_thermal_sha256_by_role',{}).get(role)
    else:
        original_sha=hashlib.sha256(compiled['actual'].model_dump_json().encode()).hexdigest()
    if profile.role!=role or profile.physical_input_sha256!=original_sha or profile.services_sha256!=technologies.network.digest(services):
        raise ValueError('Původní zdroj chlazení není svázán s aktuálním původním tepelným modelem a službami.')
    raw=profile.model_dump(mode='json');physical=case['physical_input']
    raw['physical_input_sha256']=hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
    current=technologies.AnnualCooling.model_validate(raw)
    result=calculate(case['thermal'],services,configuration,case=physical,cooling=current,
        reference=reference,reference_purpose=purpose)
    result['selected_cooling_fixed_point_binding']=dict(source_profile_sha256=technologies.network.digest(profile.model_dump(mode='json')),
        original_physical_input_sha256=original_sha,services_sha256=profile.services_sha256,
        current_physical_input_sha256=current.physical_input_sha256,
        rebinding='Only server-derived internal-gain physical input hash; all declared operation/source operands unchanged.')
    return result


def calculate(thermal,services,configuration,*,case=None,cooling=None,reference=False,reference_purpose=None,active_systems=None,ahu_result=None,solar_context=None,reference_solar_system=None,heating_emission=None):
    if reference and configuration.renewable_hub is not None and any(b.dhw_system is not None for b in configuration.renewable_hub.heat_bindings):
        from .penb_renewable_project import reference_main
        return reference_main(thermal,services,configuration,_calculate,case=case,cooling=cooling,
            reference_purpose=reference_purpose,active_systems=active_systems,ahu_result=ahu_result,
            solar_context=solar_context,reference_solar_system=reference_solar_system,heating_emission=heating_emission)
    if not reference and configuration.renewable_hub is not None:
        from .penb_renewable_project import calculate_main
        return calculate_main(thermal,services,configuration,_calculate,
            case=case,cooling=cooling,reference=False,reference_purpose=None,
            active_systems=active_systems,ahu_result=ahu_result,solar_context=solar_context,
            reference_solar_system=reference_solar_system,heating_emission=heating_emission)
    result=_calculate(thermal,services,configuration,case=case,cooling=cooling,reference=reference,
        reference_purpose=reference_purpose,active_systems=active_systems,ahu_result=ahu_result,
        solar_context=solar_context,reference_solar_system=reference_solar_system,heating_emission=heating_emission)
    if configuration.pv.stored_export_evidence is not None and 'stored_photovoltaic_grid_export'not in result:
        from .penb_stored_pv_export import apply
        result=apply(result,configuration,reference=reference)
    return result


def _calculate(thermal,services,configuration,*,case=None,cooling=None,reference=False,reference_purpose=None,active_systems=None,ahu_result=None,solar_context=None,reference_solar_system=None,heating_emission=None):
    from .penb_future_fitout import reference_service, raw_reference, active_terminal_assignments
    if cooling is not None and cooling.heat_reuse is not None and active_systems is not None:
        raise ValueError('Využití tepla samostatného chladiče s aktivní VZT potřebuje vlastní společný zdrojový port.')
    if not reference and (cooling is not None or active_systems is not None):
        penb_shared_supply.verify_heat_pump_handoff(configuration.shared_heating_dhw_supply, services)
    pending_cooling={zid for zid,use in configuration.zones.items() if reference_service(use,'cooling')}
    if cooling is not None and pending_cooling:
        raise ValueError('Souběh budoucího chlazení s podrobným chladicím zdrojem vyžaduje samostatné přiřazení zón.')
    role=reference_purpose if reference else 'actual'
    ahu_profile=active_systems.ahu.get(role) if active_systems is not None else None
    joint_emission = not reference and ahu_profile is not None and (
        configuration.heating_emissions_by_zone is not None or configuration.heating_emission is not None)
    if joint_emission != (heating_emission is not None):
        raise ValueError('Aktivní VZT vyžaduje podrobný port sdílení ze stejného hodinového modelu.')
    if joint_emission:
        from .penb_active_coupling import JOINT_EMISSION_ERROR, validate_emission_configuration
        validate_emission_configuration(configuration, active_systems)
        if cooling is not None or ahu_result is None:
            raise ValueError(JOINT_EMISSION_ERROR)
        if solar_context is not None:
            from .penb_solar_service_handoff import require_emission
            require_emission(solar_context['system'],configuration,active_systems)
        if case is None or case.model_dump(mode='json') != heating_emission.get('physical_inputs', {}).get('original'):
            raise ValueError('Port sdílení je svázán s jiným fyzickým modelem aktivní VZT.')
    for zid in pending_cooling:
        future=reference_service(configuration.zones[zid],'cooling')
        design=future.shared_ahu_cooling
        if design is None or role not in design.source_ids:
            continue
        bound=raw_reference(services['zones'].get(zid, {}),'cooling') or {}
        if bound.get('shared_ahu_cooling') != design.model_dump(mode='json'):
            raise ValueError(f'{zid}: předané zapojení společného zdroje chladu neodpovídá zadání.')
        if ahu_profile is None or ahu_result is None:
            raise ValueError('Společný zdroj chladu vyžaduje vypočtený aktivní chladič VZT příslušné role.')
    future_humidity=any(reference_service(use,'humidity') for use in configuration.zones.values())
    from .penb_fitout_humidity import active_zones as active_humidity_zones
    active_humidity=active_humidity_zones(configuration)
    if active_humidity and (ahu_profile is None or ahu_result is None):
        raise ValueError('Zbytková úprava vlhkosti vyžaduje vypočtený přívod aktivní VZT příslušné role.')
    if cooling is not None or active_systems is not None and role in active_systems.chp:
        if any(closed.penb_fitout_heat_water.bind(configuration)) or future_humidity:
            raise ValueError('Budoucí vytápění, TV a úprava vlhkosti vyžadují vlastní bilanci oddělenou od podrobného chlazení nebo kogenerace.')
    terminal_assignments={}
    if ahu_profile is not None:
        terminal_assignments=active_terminal_assignments(services['zones'], ahu_profile, role)
    if reference_solar_system is not None:
        if not reference or solar_context is not None:
            raise ValueError('Referenční zásobník vyžaduje samostatnou referenční roli.')
        from . import penb_solar_shared_reference
        return penb_solar_shared_reference.services(thermal, services, configuration,
            reference_solar_system, reference_purpose, calculate=calculate,
            case=case, cooling=cooling, active_systems=active_systems, ahu_result=ahu_result)
    if active_systems is not None and role not in set(active_systems.ahu)|set(active_systems.chp):
        active_systems=None
    if active_systems is not None:
        cooling_result=None
        if cooling is not None:
            if cooling.AHU_result_sha256 or len(cooling.rooms)!=1:
                raise ValueError('The separately declared room cooling port must serve one room and cannot duplicate the predictive AHU port.')
            cooling_result=technologies.calculate_annual_cooling(cooling,case=case,thermal=thermal,services=services,
                role=reference_purpose if reference else 'actual')
            if any(r['unmet_room_need_kwh']>1e-8 or r['unmet_AHU_need_kwh']>1e-8 for r in cooling_result['hourly']):
                raise ValueError('The selected room cooling source has an unserved load.')
        return _with_active_systems(thermal,services,configuration,cooling_result=cooling_result,reference=reference,
            reference_purpose=reference_purpose,active_systems=active_systems,ahu_result=ahu_result,case=case,
            solar_context=solar_context,terminal_assignments=terminal_assignments,heating_emission=heating_emission)
    if solar_context is not None:
        raise ValueError('Solární port aktivní soustavy vyžaduje skutečnou aktivní VZT nebo kogeneraci.')
    if cooling is None:
        return closed.calculate(thermal,services,configuration,reference=reference,reference_purpose=reference_purpose)
    if configuration.pv.thermal_preheater is not None:
        raise ValueError('Normový předehřívač s novou chladicí soustavou vyžaduje samostatnou společnou přejímku.')
    if cooling.AHU_result_sha256 or len(cooling.rooms)!=1:
        raise ValueError('Hlavní chladicí kniha nyní vyžaduje jednu přímo obslouženou místnost; aktivní VZT a dělení více místností se nesmí odhadnout.')
    if reference and any(services['zones'][r.zone_id]['residential'] for r in cooling.rooms):
        raise ValueError('Česká obytná reference chladicí dodávku nezapočítává; podrobný profil ji nesmí zapnout.')
    role=reference_purpose if reference else 'actual'
    result=technologies.calculate_annual_cooling(cooling,case=case,thermal=thermal,services=services,role=role)
    if any(r['unmet_room_need_kwh']>1e-8 or r['unmet_AHU_need_kwh']>1e-8 for r in result['hourly']):
        raise ValueError('Chladicí zdroj nepokryl skutečnou tepelnou potřebu; ideální teplotní řešení nelze použít jako pokryté.')
    cooled={z for h in thermal['hourly'] for z,row in h['zones'].items() if row['power_w']<0}
    if cooled-set(result['zones']):raise ValueError('Chladicí soustava nepokrývá všechny skutečně chlazené zóny.')
    if reference:
        from .penb_project_adapter import reference_service_flows
        services = reference_service_flows(services)
    return _with_cooling(thermal,services,configuration,cooling_result=result,reference=reference,reference_purpose=reference_purpose)


def _with_cooling(thermal,services,configuration,*,cooling_result,reference=False,reference_purpose=None):
    if reference_purpose not in (None,'classification','requirement') or (not reference and reference_purpose is not None):
        raise ValueError('Účel reference musí patřit skutečnému referenčnímu volání.')
    if not reference and configuration.pv.thermal_preheater is not None:
        from . import penb_thermal_store_project
        return penb_thermal_store_project.calculate_main(thermal,services,configuration,calculator=calculate)
    c=configuration; ids=list(services['zones']);nz=len(ids);nh=8760
    stratified = None if reference else c.stratified_dhw_store
    combined = None if reference else c.combined_stratified_store
    combined_book = None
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
        water.storage_loss_wh_l_day=7 if closed.penb_fitout_heat_water.reference_storage_volume(c)<=400 else 5;water.pipe_loss_wh_m_day=150
        from .penb_seasonal_gas import reference_input
        own_aux,reference_heating_audit=reference_input(c,reference_purpose)
        if own_aux is not None:heating.auxiliary_input=own_aux
    heat=np.array([[max(0,h['zones'][z]['power_w'])/1000 for h in thermal['hourly']] for z in ids])
    cool=np.array([[max(0,-h['zones'][z]['power_w'])/1000 for h in thermal['hourly']] for z in ids])
    flow=np.array([services['zones'][z]['mechanical_flow_m3_h'] for z in ids])
    lights=np.array([services['zones'][z]['reference_lighting_kwh' if reference else 'lighting_kwh'] for z in ids])
    draws=np.array([services['zones'][z]['dhw_l'] for z in ids]) if water.enabled else np.zeros((nz,nh))
    useful_water=draws*4.18*(water.hot_c-water.cold_c)/3600
    yearly_draw=useful_water.sum(axis=1);share=yearly_draw/yearly_draw.sum() if yearly_draw.sum()>0 else np.zeros(nz)
    # A declared non-circulating draw-only route loses heat only in a tapping
    # hour. Tank standing loss is independent of that pipe operating mode.
    pipe_active=(np.any(draws>0,axis=0) if water.pipe_loss_operation=='draw_hours' else np.ones(nh,dtype=bool))
    pipe_losses=pipe_active*water.pipe_length_m*water.pipe_loss_wh_m_day/24000 if water.enabled else np.zeros(nh)
    tank_losses=np.full(nh,water.storage_l*water.storage_loss_wh_l_day/24000) if water.enabled and stratified is None and combined is None else np.zeros(nh)
    losses=tank_losses+pipe_losses
    if water.enabled and yearly_draw.sum()==0 and np.any(losses):share=np.full(nz,1/nz)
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
    cooling_heat_reuse=None
    if (reuse_design:=cooling_result.get('heat_reuse_design')) is not None:
        from . import penb_cooling_heat_reuse
        _,future_water=closed.penb_fitout_heat_water.bind(c)
        if reference or not water.enabled or future_water or stratified is not None or combined is not None or c.pv.immersion_kw:
            raise ValueError('Přímé využití odpadního tepla vyžaduje doloženou TV stejné hodiny; vrstvení, budoucí zdroje a přebytkový ohřev potřebují vlastní společnou prioritu.')
        needs=dhw_to_generator.sum(axis=0)
        cooling_heat_reuse=penb_cooling_heat_reuse.year(reuse_design,cooling_result,needs)
        utilized=np.array([r['useful_DHW_heat_kwh'] for r in cooling_heat_reuse['hourly']])
        coverage=np.divide(utilized,needs,out=np.zeros(nh),where=needs>0.)
        dhw_to_generator=dhw_to_generator*(1.-coverage)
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
    generator_need=heat/(heating.distribution_efficiency*heating.emission_efficiency)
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
            emitted=heat[indices]/heating.emission_efficiency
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
    from .penb_renewable_project import capture_offsets
    generator_need,dhw_to_generator,renewable_ports=capture_offsets(
        services,ids,generator_need,dhw_to_generator)if not reference else(generator_need,dhw_to_generator,None)
    shared=penb_shared_supply.evaluate(generator_need.sum(axis=0),dhw_to_generator.sum(axis=0),c.shared_heating_dhw_supply) if c.shared_heating_dhw_supply is not None and not reference else None
    supply=shared['heating'] if shared else heating_supply(generator_need.sum(axis=0),c.heating_supply) if c.heating_supply is not None and not reference else None
    dhw_supply=shared['dhw'] if shared else None
    dedicated_water=penb_shared_supply.evaluate(np.zeros(nh),dhw_to_generator.sum(axis=0),c.dedicated_dhw_supply) if c.dedicated_dhw_supply is not None and not reference else None
    if dedicated_water is not None:dhw_supply=dedicated_water['dhw']
    if stratified is not None:
        dhw_supply=penb_stratified_dhw.service_supply(stratified,dhw_to_generator.sum(axis=0),
            distribution=detailed_water)
    if combined is not None:
        supply,dhw_supply,combined_book=penb_stratified_dhw.combined_service_supply(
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
    # Replaces the aggregate EER branch BEFORE service/carrier/PV allocation.
    # Single served room keeps its entire generator/network auxiliary book;
    # multi-room allocation needs its own declared sharing convention.
    cool_delivery=np.zeros_like(cool)
    zid=next(iter(cooling_result['zones']))
    cool_delivery[ids.index(zid)]=np.array([r['electricity_kwh'] for r in cooling_result['hourly']])
    heat_active=np.any(heat>1e-9,axis=0)
    auxiliary_heating=heat_active*heating.auxiliary_active_w/1000+distribution_aux
    auxiliary_audit={}
    if heating.auxiliary_input is not None:
        values,auxiliary_audit['heating']=penb_auxiliary.evaluate(heating.auxiliary_input,heat.sum(axis=0),reference=reference)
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
    shared_dhw, circulation_auxiliary = closed.penb_fitout_heat_water.shared_dhw_account(
        c,services,ids,draws,dhw_to_generator.sum(axis=0),reference=reference)
    auxiliary_dhw += circulation_auxiliary
    if detailed_water is not None:auxiliary_dhw+=detailed_water['series']['auxiliary_electricity_kwh']
    if dhw_supply is not None:auxiliary_dhw+=dhw_supply['auxiliary']
    if cooling_heat_reuse is not None:
        auxiliary_dhw+=np.array([r['additional_reuse_electricity_kwh'] for r in cooling_heat_reuse['hourly']])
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
    ledger={k:{u:np.zeros(nh) for u in USES} for k in keys}
    if cooling_heat_reuse is not None:
        ledger.setdefault('waste_heat_onsite',{u:np.zeros(nh) for u in USES})['dhw']+=utilized
    if supply is not None:
        for carrier,values in supply['carriers'].items():ledger[carrier]['heating']+=values
        ledger['ambient']['heating']+=supply['ambient']
    else:ledger[heating.carrier]['heating']+=heat_delivery.sum(axis=0)
    if dhw_supply is not None:
        for carrier,values in dhw_supply['carriers'].items():ledger[carrier]['dhw']+=values
        ledger['ambient']['dhw']+=dhw_supply['ambient']
    else:ledger[water.generator.carrier]['dhw']+=dhw_delivery.sum(axis=0)
    ledger['electricity']['heating']+=auxiliary_heating
    ledger['electricity']['dhw']+=auxiliary_dhw
    ledger['electricity']['cooling']+=cool_delivery.sum(axis=0)
    ledger['electricity']['ventilation']+=fan.sum(axis=0)
    ledger['electricity']['lighting']+=lights.sum(axis=0)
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
    recover=heat*(1/heating.emission_efficiency/heating.distribution_efficiency-1/heating.emission_efficiency)*heating.recoverable_distribution_fraction
    closed.penb_fitout_heat_water.dhw_room_recovery(recover,ids,water,losses_zone,shared_dhw,tank_losses,pipe_losses,
        detailed=detailed_water is not None)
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
    by_zone={z:dict(heating_generator_input_kwh=float(heat_delivery[i].sum()),dhw_generator_input_kwh=float(dhw_delivery[i].sum()),
        heating_kwh=float(zone_delivered[i].sum()),
        cooling_kwh=float(cool_delivery[i].sum()),residential=services['zones'][z]['residential']) for i,z in enumerate(ids)}
    # Table 4 weights reference fuel and auxiliary electricity separately;
    # unlike classification, this vector intentionally excludes pumps from H/W.
    reference_accounting={k:float(v.sum()) for k,v in actual_uses.items()}
    reference_accounting['heating']-=float(auxiliary_heating.sum())
    reference_accounting['dhw']-=float(auxiliary_dhw.sum())
    reference_accounting['auxiliary']=float(auxiliary.sum())
    months=[];start=0
    from .penb_hourly import MONTH_HOURS
    for month,n in enumerate(MONTH_HOURS,1):
        end=start+n
        months.append(dict(month=month,delivered_kwh=float(delivery[start:end].sum()),nonrenewable_primary_kwh=float(primary[start:end].sum()),
            end_uses={k:float(v[start:end].sum()) for k,v in actual_uses.items()},carriers={k:float(v[start:end].sum()) for k,v in carriers.items()},
            carrier_end_uses_kwh={k:{u:float(v[start:end].sum()) for u,v in row.items()} for k,row in ledger.items()}));start=end
    hourly=[dict(hour_of_year=i+1,delivered_kwh=float(delivery[i]),nonrenewable_primary_kwh=float(primary[i]),
        **{k+'_kwh':float(v[i]) for k,v in actual_uses.items()},**dispatch['hourly'][i]) for i in range(nh)]
    if cooling_heat_reuse is not None:
        for row,reuse in zip(hourly,cooling_heat_reuse['hourly'],strict=True):row['cooling_heat_reuse']=reuse
    return dict(selected_annual_cooling=cooling_result,annual_delivered_kwh=float(delivery.sum()),annual_nonrenewable_primary_kwh=float(primary.sum()),
        **(dict(renewable_source_ports=renewable_ports)if renewable_ports is not None else {}),
        **(dict(cooling_heat_reuse=cooling_heat_reuse) if cooling_heat_reuse is not None else {}),
        **(dict(shared_detailed_dhw=shared_dhw) if shared_dhw is not None else {}),
        annual_primary_before_export_kwh=float(raw_primary.sum()),export_credit_kwh=float(credit.sum()),
        end_uses={k:float(v.sum()) for k,v in actual_uses.items()},carriers={k:float(v.sum()) for k,v in carriers.items()},
        carrier_end_uses_kwh={k:{u:float(v.sum()) for u,v in row.items()} for k,row in ledger.items()},
        primary_carrier_end_uses_kwh={k:{u:float(v.sum()) for u,v in row.items()} for k,row in primary_ledger.items()},
        iso52000_accounting_audit=accounting,
        **(dict(photovoltaic_accounting=pv_accounting) if pv_accounting is not None else {}),
        **(dict(photovoltaic_battery_subsystem=battery_accounting) if battery_accounting is not None else {}),
        **(dict(photovoltaic_grid_export=grid_export_accounting,
            net_primary_carrier_end_uses_kwh=penb_pv_export_project.net_annual_service_book(
                primary_ledger,float(primary.sum()))) if grid_export_accounting is not None else {}),
        auxiliary_by_end_use_kwh=dict(heating=float(auxiliary_heating.sum()),dhw=float(auxiliary_dhw.sum())),
        auxiliary_input_audit=auxiliary_audit,
        **(dict(reference_heating_input_audit=reference_heating_audit) if reference_heating_audit is not None else {}),
        seasonal_heat_pump_audit=seasonal_audit,reference_ventilation_fan_audit=reference_fan_audit,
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
        auxiliary_accounting='Included once in the served heating/DHW end use; auxiliary is a non-additive breakdown.',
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
        heating_source_dispatch=(dict(mode='shared_'+c.shared_heating_dhw_supply.service_priority if shared else c.heating_supply.dispatch,sources=supply['sources'],
            maximum_balance_error_kwh=supply['maximum_balance_error_kwh'],maximum_unmet_kwh=supply['maximum_unmet_kwh'],
            scope='EN15316-1 dedicated allocation; optional efficiency-point boiler or bounded EN15316-4-2 continuous electric modulation; other sources use declared performance, full Czech equipment acceptance remains open') if supply is not None and combined is None else None),
        verification_gaps=[
            'Úplné TZB podle všech příslušných částí EN 15316 nebylo možné ověřit, protože dílčí kotel a výslovné rozvody ještě nepokrývají všechny zdroje, sdílení, finální české ověření distribuce a souběh služeb.',
            'Započtení baterie a přebytkového předehřevu do platného PENB nebylo možné potvrdit, protože jejich řízení a české normové alokační volby nejsou doložené.'])


def _with_active_systems(thermal,services,configuration,*,cooling_result,reference=False,reference_purpose=None,active_systems=None,
        ahu_result=None,case=None,solar_context=None,terminal_assignments=None,heating_emission=None):
    if reference_purpose not in (None,'classification','requirement') or (not reference and reference_purpose is not None):
        raise ValueError('Účel reference musí patřit skutečnému referenčnímu volání.')
    if active_systems is not None and (configuration.pv.thermal_preheater is not None or configuration.pv.immersion_kw):
        raise ValueError('The active source/immersion dispatch requires its shared current thermal-store loop.')
    if not reference and configuration.pv.thermal_preheater is not None:
        from . import penb_thermal_store_project
        return penb_thermal_store_project.calculate_main(thermal,services,configuration,calculator=calculate)
    c=configuration; ids=list(services['zones']);nz=len(ids);nh=8760
    stratified = None if reference else c.stratified_dhw_store
    combined = None if reference else c.combined_stratified_store
    combined_book = None
    combined_humidity_header = None
    if stratified is not None or combined is not None:
        from . import penb_stratified_dhw
        penb_stratified_dhw.validate_configuration(c)
    role=reference_purpose if reference else 'actual'
    cool=np.array([[max(0,-h['zones'][z]['power_w'])/1000 for h in thermal['hourly']] for z in ids])
    from . import penb_detailed_ahu_models as detailed_ahu
    source_profile=active_systems.ahu.get(role) if active_systems is not None else None
    shared_cooling=None;shared_cooling_audit={}
    active_coils=None;chp_profile=None;chp_heat_request=None;chp_probe=None
    if active_systems is not None:
        from . import penb_active_composition,penb_chp_annual
        chp_profile=active_systems.chp.get(role)
        if reference:
            from .penb_project_adapter import reference_service_flows
            projected = reference_service_flows(services)
            if chp_profile is not None and projected is not services:
                if chp_profile.services_sha256 != technologies.network.digest(services):
                    raise ValueError('Referenční kogenerace neodpovídá původním soustavovým vstupům.')
                chp_profile = chp_profile.model_copy(update={'services_sha256': technologies.network.digest(projected)})
            services = projected
        if terminal_assignments:
            from .penb_fitout_shared_cooling import SharedCooling
            reference_humidity_units = ()
            if reference and detailed_ahu.selected(source_profile):
                from .penb_detailed_ahu_services import reference_shared_humidity_units
                reference_humidity_units = reference_shared_humidity_units(source_profile, services['zones'], terminal_assignments)
            shared_cooling=SharedCooling(services['zones'],terminal_assignments,cool,role=role,
                reference_humidity_units=reference_humidity_units)
            shared_cooling.prepare_storage(active_systems,ahu_result,case,thermal,services)
        active_coils=penb_active_composition.coil_energy_ports(active_systems,ahu_result,case,services,role,
            **(dict(shared_cooling=shared_cooling) if shared_cooling else {}))
        if shared_cooling:shared_cooling_audit=shared_cooling.summary()
    cooling_store_context=None;cooling_heat_storage=None
    if not reference and active_systems is not None and active_systems.cooling_heat_storage is not None:
        from . import penb_cooling_heat_store
        if active_systems.cooling_heat_storage.method==penb_cooling_heat_store.SOLAR_METHOD:
            if solar_context is None or stratified is not None or combined is not None:
                raise ValueError('Solární využití tepla potřebuje jediný společný solární zásobník bez druhého souběžného zásobníku.')
            if chp_profile is not None:
                from .penb_solar_service_handoff import require_chp
                require_chp(solar_context['system'],configuration,active_systems)
            bound_system,cooling_store_context=penb_cooling_heat_store.prepare_solar(
                active_systems.cooling_heat_storage,active_coils,solar_context['system'])
            # Runtime availability is owned by the actual condenser book;
            # keep the registered original and its source evidence unchanged.
            solar_context=dict(solar_context,system=bound_system)
        else:
            if (stratified is None and combined is None) or solar_context is not None or chp_profile is not None:
                raise ValueError('Nabíjení odpadním teplem vyžaduje vlastní zásobník metody A; další společné výrobny potřebují vlastní prioritu.')
            bound_store,cooling_store_context=penb_cooling_heat_store.prepare(
                active_systems.cooling_heat_storage,active_coils,combined if combined is not None else stratified)
            if combined is not None:combined=bound_store
            else:stratified=bound_store
    independent_store = combined if combined is not None else stratified
    if chp_profile is not None:
        backup=active_systems.chp_backup.get(role)
        if independent_store is not None and ('dhw' in chp_profile.heat_service_priority
                or (backup is not None and backup.dhw!='absent')
                or chp_profile.system_id in independent_store.conversions or chp_profile.system_id in independent_store.heat_pump_profiles):
            raise ValueError('Kogenerace a vrstvený zásobník TV mohou sdílet elektrickou bilanci jen s oddělenými tepelnými zdroji.')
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
        water.storage_loss_wh_l_day=7 if closed.penb_fitout_heat_water.reference_storage_volume(c)<=400 else 5;water.pipe_loss_wh_m_day=150
        from .penb_seasonal_gas import reference_input
        own_aux,reference_heating_audit=reference_input(c,reference_purpose)
        if own_aux is not None:heating.auxiliary_input=own_aux
    heat=np.array([[max(0,h['zones'][z]['power_w'])/1000 for h in thermal['hourly']] for z in ids])
    emission_audit=None
    room_emitter_input=None
    if heating_emission is not None:
        from . import penb_emission_network
        port=penb_emission_network.service_input(thermal,configuration,heating_emission,fixed_active_supply=True)
        if set(port['emitter_input_kwh'])!=set(ids):
            raise ValueError('Hodinový vstup sdílení neodpovídá úplnému inventáři zón.')
        room_emitter_input=np.array([port['emitter_input_kwh'][z] for z in ids])
        emission_audit=port['audit']
    flow=np.array([services['zones'][z]['mechanical_flow_m3_h'] for z in ids])
    lights=np.array([services['zones'][z]['reference_lighting_kwh' if reference else 'lighting_kwh'] for z in ids])
    draws=np.array([services['zones'][z]['dhw_l'] for z in ids]) if water.enabled else np.zeros((nz,nh))
    allocation_design=active_systems.cooling_heat_allocation if not reference and active_systems is not None else None
    allocation_future_heat,allocation_future_water=(closed.penb_fitout_heat_water.bind(c)
        if allocation_design is not None else ({},{}))
    defer_fitout=allocation_design is not None and any(
        r.service=='heating' and r.target_id in allocation_future_heat
        or r.service=='dhw' and r.target_id.startswith(('future_DHW:','shared_future_DHW:'))
        for r in allocation_design.recipients)
    # Future emitters consume useful room needs. For selected reuse, postpone
    # their service conversion until the shared rejection budget is settled.
    # Do not calculate a full-load future source and scale its result later.
    if defer_fitout:
        # These draws belong to their own future header, even if the ordinary
        # common header has no draw. Its standing loss keeps only real owners.
        for zid in allocation_future_water:draws[ids.index(zid)]=0.
    fitout=None if defer_fitout else closed.penb_fitout_heat_water.calculate(c,ids,heat,draws,services,reference=reference,
        shared_ahu_heating=ahu_result is not None and active_systems is not None and role in active_systems.ahu,
        terminal_assignments=terminal_assignments,thermal=thermal,
        solar_system=solar_context['system'] if solar_context is not None else None)
    shared_fitout_heat = fitout.get('shared_heating', {}) if fitout else {}
    local_heating = fitout.get('local_supplemental_heating', {}) if fitout else {}
    residential_coverage = None if reference else c.shared_ahu_residential_heating
    if residential_coverage is not None:
        if services.get('shared_ahu_residential_heating') != residential_coverage.model_dump(mode='json'):
            raise ValueError('Předané obytné pokrytí zdrojů neodpovídá doložené konfiguraci.')
        if not shared_fitout_heat or any(value is not None for value in (chp_profile, combined)):
            raise ValueError('Obytné pokrytí z jednoho společného rozdělovače vyžaduje úplnou bilanci připojených zdrojů.')
    useful_water=draws*4.18*(water.hot_c-water.cold_c)/3600
    yearly_draw=useful_water.sum(axis=1);share=yearly_draw/yearly_draw.sum() if yearly_draw.sum()>0 else np.zeros(nz)
    # A declared non-circulating draw-only route loses heat only in a tapping
    # hour. Tank standing loss is independent of that pipe operating mode.
    pipe_active=(np.any(draws>0,axis=0) if water.pipe_loss_operation=='draw_hours' else np.ones(nh,dtype=bool))
    pipe_losses=pipe_active*water.pipe_length_m*water.pipe_loss_wh_m_day/24000 if water.enabled else np.zeros(nh)
    tank_losses=np.full(nh,water.storage_l*water.storage_loss_wh_l_day/24000) if water.enabled and stratified is None and combined is None else np.zeros(nh)
    losses=tank_losses+pipe_losses
    if water.enabled and yearly_draw.sum()==0 and np.any(losses):
        if defer_fitout:
            owners=np.array([zid not in allocation_future_water for zid in ids],dtype=bool)
            if not np.any(owners):raise ValueError('Skutečný společný zásobník TV nemá vlastní zónu odběru.')
            share=owners/owners.sum()
        elif fitout is None:
            share=np.full(nz,1/nz)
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
    cooling_heat_reuse=None
    if not reference and active_systems is not None and active_systems.cooling_heat_reuse is not None:
        from . import penb_cooling_heat_reuse
        _,future_water=closed.penb_fitout_heat_water.bind(c)
        if (not water.enabled or future_water or independent_store is not None or solar_context is not None
                or chp_profile is not None or c.shared_ahu_residential_heating is not None):
            raise ValueError('Využití tepla společného chladiče vyžaduje samostatný hodinový odběr TV; další výroba a zásobníky potřebují vlastní prioritu.')
        needs=dhw_to_generator.sum(axis=0)
        cooling_heat_reuse=penb_cooling_heat_reuse.active_year(active_systems.cooling_heat_reuse,active_coils,needs)
        utilized=np.array([r['useful_DHW_heat_kwh'] for r in cooling_heat_reuse['hourly']])
        coverage=np.divide(utilized,needs,out=np.zeros(nh),where=needs>0.)
        dhw_to_generator=dhw_to_generator*(1.-coverage)
    cooling_heat_allocation=None
    recovered_room_heat=np.zeros_like(heat)
    recovered_header_heat=np.zeros_like(heat)
    recovered_dhw_heat=np.zeros(nh)
    future_dhw_credits={}
    if not reference and active_systems is not None and active_systems.cooling_heat_allocation is not None:
        from . import penb_cooling_heat_allocation
        design=active_systems.cooling_heat_allocation
        following_chp=penb_cooling_heat_allocation.following_chp_evidence(design,chp_profile)
        future_heat,future_water=closed.penb_fitout_heat_water.bind(c)
        heating_targets={r.target_id for r in design.recipients if r.service=='heating'}
        water_targets={r.target_id for r in design.recipients if r.service=='dhw'}
        future_ports=closed.penb_fitout_heat_water.future_dhw_header_ports(c,services) if defer_fitout else {}
        future_header_targets=future_ports.keys()
        if (heating_targets-set(ids) or water_targets-({'building_DHW_header'}|future_header_targets)
                or 'building_DHW_header' in water_targets and not water.enabled):
            raise ValueError('Příjemci tepla musí být vlastní zóny, společný odběr TV nebo existující future_DHW:<zóna> či shared_future_DHW:<zásobník>.')
        # A technically specified future tap is already owned by the common
        # detailed network. Only unspecified future services export separate
        # headers. bind() checks that the two sets are disjoint and complete;
        # sharing the common network does not create another receiver alias.
        common_dhw_owners=set(ids)-set(future_water)
        if water.shared_detailed_scope is not None:
            declared_owners=set(water.shared_detailed_scope.existing_zone_ids+water.shared_detailed_scope.future_zone_ids)
            if declared_owners!=common_dhw_owners:
                raise ValueError('Společná podrobná TV musí vlastnit právě odběry mimo samostatné budoucí hlavičky.')
        header_targets={r.target_id for r in design.recipients if r.heating_boundary is not None}
        if header_targets and (room_emitter_input is None or header_targets & set(future_heat)):
            raise ValueError('Společný otopný rozdělovač potřebuje vlastní podrobný párový výpočet sdílení.')
        if (heating_targets and room_emitter_input is not None and heating_targets!=header_targets
                or independent_store is not None or solar_context is not None
                or c.shared_ahu_residential_heating is not None):
            raise ValueError('Využití tepla s podrobným sdílením potřebuje stejný fyzický rozdělovač; jiná výroba a zásobník vyžadují vlastní společnou prioritu.')
        local_targets={z for z,row in future_heat.items() if row.local_supplemental_heating} & heating_targets
        if local_targets and design.before_local_supplemental_basis is None:
            raise ValueError('Využití tepla před místním doplňkovým zdrojem potřebuje doložené pořadí provozu.')
        header_load=(room_emitter_input/heating.distribution_efficiency if header_targets else None)
        needs={r.key:((header_load if r.target_id in header_targets else heat)[ids.index(r.target_id)].tolist() if r.service=='heating'
            else dhw_to_generator.sum(axis=0).tolist() if r.target_id=='building_DHW_header'
            else future_ports[r.target_id]['need_kwh'].tolist()) for r in design.recipients}
        cooling_heat_allocation=penb_cooling_heat_allocation.active_year(design,active_coils,needs)
        if following_chp is not None:cooling_heat_allocation['following_CHP']=following_chp
        cooling_heat_allocation['DHW_recipient_ownership']={
            target:dict(zone_ids=sorted(common_dhw_owners if target=='building_DHW_header'
                    else future_ports[target]['need_by_zone']),
                demand_boundary='common_generator_header_after_distribution_and_pump_heat'
                    if target=='building_DHW_header' else 'future_generator_header_after_owned_losses',
                detailed_distribution=target=='building_DHW_header' and detailed_water is not None)
            for target in sorted(water_targets)}
        for recipient in design.recipients:
            used=np.array([row['recipients'][recipient.key]['useful_heat_kwh']
                for row in cooling_heat_allocation['hourly']])
            if recipient.service=='heating':
                (recovered_header_heat if recipient.heating_boundary else recovered_room_heat)[ids.index(recipient.target_id)]+=used
            elif recipient.target_id=='building_DHW_header':recovered_dhw_heat+=used
            else:
                header=future_ports[recipient.target_id]
                for zid,need in header['need_by_zone'].items():
                    fraction=np.divide(need,header['need_kwh'],out=np.zeros(nh),where=header['need_kwh']>0.)
                    future_dhw_credits[zid]=used*fraction
        # Room credit is useful heat, before emission/distribution conversion.
        # It never displaces the separate AHU heater or humidity reheat load.
        heat=np.maximum(0.,heat-recovered_room_heat)
        water_need=dhw_to_generator.sum(axis=0)
        coverage=np.divide(recovered_dhw_heat,water_need,out=np.zeros(nh),where=water_need>0.)
        dhw_to_generator=dhw_to_generator*(1.-coverage)
        if defer_fitout:
            # Every future thermal service is evaluated once, after allocation.
            fitout=closed.penb_fitout_heat_water.calculate(c,ids,heat,draws,services,reference=False,
                shared_ahu_heating=ahu_result is not None,terminal_assignments=terminal_assignments,thermal=thermal,
                dhw_header_credits=future_dhw_credits)
            shared_fitout_heat=fitout.get('shared_heating',{})
            local_heating=fitout.get('local_supplemental_heating',{})
        if header_targets:
            cooling_heat_allocation['common_emission_header'] = dict(
                standard='ČSN EN15316-1:2018 5.1.4,6.7,6.8; ČSN EN15316-2:2018 rovnice22/23',
                source_boundary='before_existing_common_distribution_and_emitters',
                original_header_need_kwh={z:float(header_load[ids.index(z)].sum()) for z in sorted(header_targets)},
                recovered_header_heat_kwh={z:float(recovered_header_heat[ids.index(z)].sum()) for z in sorted(header_targets)},
                paired_emission_and_common_losses_unchanged=True,nonlinear_source_scaled_after_calculation=False)
    fan=np.zeros((nz,nh));reference_fan_audit={}
    owned_fan_rooms=({z.zone_id for z in source_profile.zones} if detailed_ahu.selected(source_profile) else
        {z for g in (source_profile.central_groups or []) if g.recirculation is not None or g.reference_fan_design is not None for z in g.room_ids} if source_profile is not None else set())
    for i,z in enumerate(ids):
        if z in owned_fan_rooms:continue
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
    generator_need=(heat/(heating.distribution_efficiency*heating.emission_efficiency)
        if room_emitter_input is None else room_emitter_input/heating.distribution_efficiency)
    generator_need=np.maximum(0.,generator_need-recovered_header_heat)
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
            emitted=heat[indices]/heating.emission_efficiency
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
    profile=active_systems.ahu.get(role) if active_systems is not None else None
    if detailed_ahu.selected(profile):
        if ahu_result is None or ahu_result.get('method')!=detailed_ahu.METHOD or ahu_result.get('source_profile_sha256')!=technologies.network.digest(profile.model_dump(mode='json')):
            raise ValueError('Actual physical fan budgets require their own current detailed AHU source book.')
        for i,z in enumerate(ids):fan[i]=ahu_result['fan_electricity_by_zone_kwh'][z]
    if profile is not None and any(g.recirculation is not None or g.reference_fan_design is not None for g in profile.central_groups or []):
        from .penb_active_recirculation_main import fan_book as central_fan_book
        central_fans=central_fan_book(profile,{z:fan[i].tolist()for i,z in enumerate(ids)},services,reference=reference)
        for i,z in enumerate(ids):fan[i]=central_fans[z]
        if reference:
            for g in profile.central_groups:
                design=g.reference_fan_design
                if design is None and g.recirculation is None:continue
                nominal=design.nominal_flow_m3_h if design is not None else g.recirculation.nominal_supply_flow_m3_h
                basis=design.source_basis if design is not None else g.recirculation.fan_product_basis
                count=design.fan_count if design is not None else g.recirculation.fan_count
                for z in g.room_ids:
                    reference_fan_audit[z]=dict(purpose=reference_purpose,physical_device_id=g.physical_device_id,
                        normalization_basis='source_declared_common_actual_total_flow',
                        nominal_flow_m3_h=nominal,fan_count=count,
                        source_basis=basis.model_dump(mode='json'),
                        annual_electricity_kwh=math.fsum(central_fans[z]),complete_method_verified=False)
    for zid, terminal in shared_fitout_heat.items():
        generator_need[ids.index(zid)] += terminal['generator_output_need']
    solar = None
    solar_room_ports = None
    solar_service_handoff = None
    useful_from_store = None
    useful_dhw_from_store = None
    water_store = None
    if solar_context is not None:
        from . import penb_solar_thermal_main
        solar_system = penb_solar_thermal_main.validate(
            configuration, solar_context['system'], active_systems=active_systems)
        if reference or cooling_result is not None:
            raise ValueError('Solární port aktivní soustavy je určen pro hodnocenou budovu bez samostatného chlazení.')
        room_request = generator_need if (shared_fitout_heat or room_emitter_input is not None) and solar_system.serve_heating else None
        water_request = None
        if residential_coverage is not None and residential_coverage.shared_dhw is not None and solar_system.serve_dhw:
            if solar_system.project_connections is None:
                raise ValueError('Společná obytná TV vyžaduje doložené připojení zásobníku a zón odběru.')
            water_request = dhw_to_generator
        solar = penb_solar_thermal_main.service_ports(solar_context, configuration, thermal, services,
            generator_need, useful_water, dhw_to_generator,detailed_water=detailed_water,fitout=fitout)
        if solar_system.service_handoff is not None:
            from .penb_solar_service_handoff import receipt as solar_handoff_receipt
            solar_service_handoff=solar_handoff_receipt(solar_system,ids,generator_need,dhw_to_generator,
                solar['residual_heating_by_zone'],solar['residual_dhw_by_zone'])
        if cooling_store_context is not None:
            cooling_heat_storage=penb_cooling_heat_store.finalize_solar(cooling_store_context,solar['audit'])
        generator_need = solar['residual_heating_by_zone']
        dhw_to_generator = solar['residual_dhw_by_zone']
        if water_request is not None:
            displaced = water_request-dhw_to_generator
            integrated = solar_system.method_a_store is not None
            if integrated:
                connected = set(solar_system.project_connections.dhw)-{zid for zid, entries in fitout['audit'].items() if 'dhw' in entries}
                useful_dhw_from_store = np.where(np.isin(ids,list(connected))[:,None],solar['useful_dhw_by_zone'],0.)
            else:
                useful_dhw_from_store = displaced
            if (np.any(displaced < -1e-8) or np.any(useful_dhw_from_store < -1e-8)
                    or np.any(useful_dhw_from_store > np.minimum(useful_water,displaced)+1e-8)):
                raise ArithmeticError('Užitečný výstup zásobníku překročil fyzickou dodávku nebo potřebu TV.')
            useful_dhw_from_store = np.clip(useful_dhw_from_store,0.,useful_water)
            water_store = dict(source_basis=solar_system.project_connections.source_basis.model_dump(mode='json'),
                useful_heat_kwh=float(useful_dhw_from_store.sum()))
            if integrated:
                water_store.update(physical_store_id=solar_system.method_a_store.layout.store.physical_store_id,
                    thermal_output_kwh=float(displaced.sum()),
                    thermal_output_by_zone_kwh={zid:float(displaced[i].sum()) for i,zid in enumerate(ids) if zid in connected})
        if room_request is not None:
            room_useful = heat.copy()
            for zid, terminal in shared_fitout_heat.items():
                room_useful[ids.index(zid)] = terminal['useful_need']
            store_output = room_request-generator_need
            useful_ratio = np.divide(room_useful,room_request,out=np.zeros_like(room_useful),where=room_request>0.)
            useful_from_store = store_output*useful_ratio
            connections = solar_system.project_connections
            linked = set(connections.heating) if connections is not None else set(ids)
            by_zone = {zid:dict(generator_output_need_kwh=float(room_request[i].sum()),
                store_output_kwh=float(store_output[i].sum()),
                central_backup_output_kwh=float(generator_need[i].sum()),
                useful_heat_from_store_kwh=float(useful_from_store[i].sum()))
                for i,zid in enumerate(ids) if zid in linked and (zid in shared_fitout_heat or np.any(room_request[i]))}
            solar_room_ports = dict(by_zone=by_zone,store_output_kwh=float(store_output.sum()),
                useful_heat_from_store_kwh=float(useful_from_store.sum()),
                source_basis=connections.source_basis.model_dump(mode='json') if connections is not None else None,
                store_output_kind='integrated_store_output' if solar_system.method_a_store is not None else 'solar_only_output',
                applied_before_AHU_coil=True)
    humidity_generator_need=np.zeros_like(generator_need)
    if active_coils is not None:
        generator_need+=active_coils['heating_need']+active_coils['humidity_heat_need']
        humidity_generator_need=active_coils['humidity_heat_need'].copy()
        if combined is not None and np.any(humidity_generator_need):
            humidity_units={d.physical_device_id for d in source_profile.devices
                if d.heating_coil is not None and (d.dehumidification_reheat_service=='humidity'
                    or d.adiabatic_reheat_service=='humidity')} if detailed_ahu.selected(source_profile) else set()
            combined_humidity_header=penb_stratified_dhw.validate_heating_humidity_header(combined,humidity_units)
        fan+=active_coils['ventilation_electricity']
    from .penb_renewable_project import capture_offsets
    generator_need,dhw_to_generator,renewable_ports=capture_offsets(
        services,ids,generator_need,dhw_to_generator,humidity_generator_need)if not reference else(generator_need,dhw_to_generator,None)
    if renewable_ports is not None:
        humidity_generator_need=np.asarray([renewable_ports['residual_humidity_by_zone_kwh'][z]for z in ids])
    source_generator_need=generator_need.copy()
    source_humidity_need=humidity_generator_need.copy()
    source_dhw_need=dhw_to_generator.copy()
    if chp_profile is not None:
        raw=chp_profile.model_dump(mode='json');raw['physical_input_sha256']=penb_active_composition.physical_sha(case)
        chp_profile=penb_chp_annual.AnnualCHP.model_validate(raw)
        demands=dict(heating=(generator_need-humidity_generator_need).sum(axis=0).tolist(),
            humidity=humidity_generator_need.sum(axis=0).tolist())
        if independent_store is None:
            demands['dhw']=dhw_to_generator.sum(axis=0).tolist()
        if any(any(demands[u]) for u in set(demands)-set(chp_profile.heat_service_priority)):
            raise ValueError('CHP heat dispatch omits an actually used service.')
        chp_heat_request={u:demands[u] for u in chp_profile.heat_service_priority}
        chp_source_services={k:v for k,v in services.items()if k not in {'_renewable_hub_capture','_renewable_hub_offsets'}}
        chp_probe=penb_chp_annual.calculate_annual_chp(chp_profile,case=case,thermal=thermal,services=chp_source_services,role=role,
            generator_heat_by_service=chp_heat_request,electrical_load_by_service={u:[0.]*nh for u in USES if u!='auxiliary'},non_epb_load_kwh=[0.]*nh)
        for use,values in chp_probe['backup_heat_by_service_kwh'].items():
            if any(values) and (backup is None or getattr(backup,use)=='absent'):
                raise ValueError('CHP capacity left unserved '+use+' heat without an explicitly installed source-backed backup; legacy defaults are not equipment.')
        heat_only=generator_need-humidity_generator_need
        hweights=np.divide(heat_only,heat_only.sum(axis=0),out=np.zeros_like(heat_only),where=heat_only.sum(axis=0)>0)
        mweights=np.divide(humidity_generator_need,humidity_generator_need.sum(axis=0),out=np.zeros_like(heat_only),where=humidity_generator_need.sum(axis=0)>0)
        humidity_generator_need=mweights*np.asarray(chp_probe['backup_heat_by_service_kwh'].get('humidity',[0.]*nh))
        generator_need=hweights*np.asarray(chp_probe['backup_heat_by_service_kwh'].get('heating',[0.]*nh))+humidity_generator_need
        if independent_store is None:
            wweights=np.divide(dhw_to_generator,dhw_to_generator.sum(axis=0),out=np.zeros_like(dhw_to_generator),where=dhw_to_generator.sum(axis=0)>0)
            dhw_to_generator=wweights*np.asarray(chp_probe['backup_heat_by_service_kwh'].get('dhw',[0.]*nh))
        if (np.any(generator_need) and heating.kind=='none') or (np.any(dhw_to_generator) and not water.enabled):
            raise ValueError('CHP capacity left unserved heat without a declared backup source.')
    heating_backup_installed=(chp_profile is None or backup is not None and
        (backup.heating!='absent' or backup.humidity!='absent'))
    dhw_backup_installed=(chp_profile is None or backup is not None and backup.dhw!='absent')
    # An inherited detailed boiler may consume standby fuel even at zero
    # demand. It is not installed merely because a legacy configuration
    # contains it; run only the explicitly declared CHP backup source.
    heating_request = generator_need.sum(axis=0)
    keep_source_series = residential_coverage is not None or solar_room_ports is not None
    useful_by_zone = None
    if keep_source_series:
        useful_by_zone = heat.copy()
        for zid, terminal in shared_fitout_heat.items():
            useful_by_zone[ids.index(zid)] += terminal['useful_need']
        if useful_from_store is not None:
            useful_by_zone = np.maximum(0.,useful_by_zone-useful_from_store)
        for zid, row in ahu_result['zones'].items():
            useful_by_zone[ids.index(zid)] += [
                hour['coil_useful_heat_by_service_kwh']['heating'] for hour in row['hourly']]
    table_limit = None
    if residential_coverage is not None and residential_coverage.tabular_bivalent is not None:
        residential = [ids.index(zid) for zid in residential_coverage.residential_zone_ids]
        table_limit = closed.penb_fitout_heat_water.tabular_heating_cap(residential_coverage,heating_request,
            useful_by_zone=useful_by_zone[residential],
            useful_from_store=useful_from_store[residential] if useful_from_store is not None else None)
    shared=penb_shared_supply.evaluate(heating_request, dhw_to_generator.sum(axis=0),
        c.shared_heating_dhw_supply, include_operating_series=keep_source_series,
        heating_output_limits=table_limit
        ) if c.shared_heating_dhw_supply is not None and not reference and (heating_backup_installed or dhw_backup_installed) else None
    supply=shared['heating'] if shared else heating_supply(heating_request, c.heating_supply,
        include_operating_series=keep_source_series,primary_output_limit=table_limit
        ) if c.heating_supply is not None and not reference and heating_backup_installed else None
    dhw_supply=shared['dhw'] if shared else None
    dedicated_water=penb_shared_supply.evaluate(np.zeros(nh),dhw_to_generator.sum(axis=0),c.dedicated_dhw_supply) if c.dedicated_dhw_supply is not None and not reference and dhw_backup_installed else None
    if dedicated_water is not None:dhw_supply=dedicated_water['dhw']
    if stratified is not None:
        dhw_supply=penb_stratified_dhw.service_supply(stratified,dhw_to_generator.sum(axis=0),
            distribution=detailed_water)
        if cooling_store_context is not None:
            cooling_heat_storage=penb_cooling_heat_store.finalize(cooling_store_context,dhw_supply['physical_book'])
    if combined is not None:
        supply,dhw_supply,combined_book=penb_stratified_dhw.combined_service_supply(
            combined,generator_need.sum(axis=0),dhw_to_generator.sum(axis=0),distribution=detailed_water)
        if cooling_store_context is not None:
            cooling_heat_storage=penb_cooling_heat_store.finalize(cooling_store_context,combined_book)
        has_store_heating_backup = chp_profile is None or (backup is not None and backup.heating!='absent')
        if not has_store_heating_backup and (np.any(supply['generator_input']) or np.any(supply['auxiliary'])):
            raise ValueError('Nabíjení společného zásobníku pro vytápění vyžaduje výslovně doložený záložní zdroj kogenerace.')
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
    # Replaces the aggregate EER branch BEFORE service/carrier/PV allocation.
    # Single served room keeps its entire generator/network auxiliary book;
    # multi-room allocation needs its own declared sharing convention.
    cool_delivery=cool/cd/ce/eer if cooling_result is None else np.zeros_like(cool)
    cool_delivery=replace_cooling_delivery(cool_delivery,cool,ids,c)
    independent_fitout_cooling={}
    if shared_cooling:
        from .penb_future_fitout import reference_service,cooling_parameters
        shared_zones={zid for plant in shared_cooling_audit.values() for zid in plant['terminals_by_zone']}
        for index,zid in enumerate(ids):
            future=reference_service(c.zones.get(zid),'cooling')
            if future is not None and zid not in shared_zones:
                factor,distribution,emission=cooling_parameters(future.cooling_distribution_boundary)
                independent_fitout_cooling[zid]=dict(source_basis=future.source_basis.model_dump(mode='json'),
                    generation_factor=factor,distribution_efficiency=distribution,emission_efficiency=emission,
                    delivered_kwh=float(cool_delivery[index].sum()),useful_need_kwh=float(cool[index].sum()))
        for plant in shared_cooling_audit.values():
            for zid in plant['terminals_by_zone']:
                index=ids.index(zid)
                cool_delivery[index]=shared_cooling.electricity[index]
    if cooling_result is not None:
        zid=next(iter(cooling_result['zones']))
        cool_delivery[ids.index(zid)]=np.array([r['electricity_kwh'] for r in cooling_result['hourly']])
    if active_coils is not None:cool_delivery+=active_coils['cooling_electricity']
    if reference:
        cool_delivery[[services['zones'][zid]['residential'] for zid in ids],:]=0.
    humidity_fraction=np.divide(humidity_generator_need.sum(axis=0),generator_need.sum(axis=0),out=np.zeros(nh),where=generator_need.sum(axis=0)>0)
    humidity_fraction_by_zone=np.divide(humidity_generator_need,generator_need,out=np.zeros_like(generator_need),where=generator_need>0)
    humidity_delivery=heat_delivery*humidity_fraction_by_zone
    heat_delivery=heat_delivery-humidity_delivery
    heat_active=np.any(heat>1e-9,axis=0) if active_coils is None else np.any(source_generator_need>1e-9,axis=0)
    auxiliary_heating=heat_active*heating.auxiliary_active_w/1000+distribution_aux
    auxiliary_audit={}
    if heating.auxiliary_input is not None:
        values,auxiliary_audit['heating']=penb_auxiliary.evaluate(heating.auxiliary_input,source_generator_need.sum(axis=0),reference=reference)
        auxiliary_heating=values+distribution_aux
    if reference and c.heating_circuits:
        # Preserve the installed pump design powers in the existing working
        # Czech reference rule; never turn them into zero because the actual
        # common auxiliary field is correctly disabled. Full reference
        # operating/control choices remain a separately disclosed gap.
        auxiliary_heating+=heat_active*.54*sum(circuit.pump.design_electric_kw for circuit in c.heating_circuits if circuit.pump is not None)
    if supply is not None:auxiliary_heating=auxiliary_heating+supply['auxiliary']
    auxiliary_dhw=np.any(source_dhw_need>1e-9,axis=0)*water.generator.auxiliary_active_w/1000 if water.enabled else np.zeros(nh)
    if water.enabled and water.generator.auxiliary_input is not None:
        auxiliary_dhw,auxiliary_audit['dhw']=penb_auxiliary.evaluate(water.generator.auxiliary_input,source_dhw_need.sum(axis=0),reference=reference)
    shared_dhw, circulation_auxiliary = closed.penb_fitout_heat_water.shared_dhw_account(
        c,services,ids,draws,source_dhw_need.sum(axis=0),reference=reference)
    auxiliary_dhw += circulation_auxiliary
    if detailed_water is not None:auxiliary_dhw+=detailed_water['series']['auxiliary_electricity_kwh']
    if dhw_supply is not None:auxiliary_dhw+=dhw_supply['auxiliary']
    if cooling_heat_reuse is not None:
        auxiliary_dhw+=np.array([r['additional_reuse_electricity_kwh'] for r in cooling_heat_reuse['hourly']])
    solar_storage_aux=(cooling_heat_storage is not None and cooling_heat_storage['method']==penb_cooling_heat_store.SOLAR_METHOD)
    if cooling_heat_storage is not None and not solar_storage_aux:
        auxiliary_heating+=np.array([r['additional_reuse_electricity_by_service_kwh']['heating'] for r in cooling_heat_storage['hourly']])
        auxiliary_dhw+=np.array([r['additional_reuse_electricity_by_service_kwh']['dhw'] for r in cooling_heat_storage['hourly']])
    auxiliary_humidity=auxiliary_heating*humidity_fraction
    auxiliary_heating=auxiliary_heating-auxiliary_humidity
    if solar_storage_aux:
        # This tank displaces room/DHW headers before AHU heat is added.
        # Its own explicit reuse auxiliaries cannot inherit the boiler's
        # separate humidity-reheat share.
        auxiliary_heating+=np.array([r['additional_reuse_electricity_by_service_kwh']['heating'] for r in cooling_heat_storage['hourly']])
        auxiliary_dhw+=np.array([r['additional_reuse_electricity_by_service_kwh']['dhw'] for r in cooling_heat_storage['hourly']])
    if cooling_heat_allocation is not None:
        # Explicit reuse service shares do not inherit the boiler's H/RH split.
        for service,values in [('heating',auxiliary_heating),('dhw',auxiliary_dhw)]:
            values+=np.array([row['additional_reuse_electricity_by_service_kwh'][service]
                for row in cooling_heat_allocation['hourly']])
    if fitout is not None:
        auxiliary_heating+=fitout['auxiliary']['heating']
        auxiliary_dhw+=fitout['auxiliary']['dhw']
    humidity_electric=(np.zeros((nz,nh)) if active_coils is None else active_coils['humidity_electricity'])
    humidity_carriers={} if active_coils is None else active_coils.get('humidity_non_electric_carrier_inputs',{})
    local_humidity=None;local_humidity_inputs={};local_humidity_coupling=None
    if ahu_result is not None:
        from . import penb_fitout_active_humidity
        local_humidity=penb_fitout_active_humidity.book(c,ahu_result,role)
        if local_humidity['audit'].keys() != closed.penb_fitout_humidity.selected(c).keys():
            raise ValueError('Každá zóna s místní úpravou musí mít právě jeden soustavový účet vlhkosti.')
        local_humidity_inputs=local_humidity['carriers']
        local_humidity_coupling=penb_fitout_active_humidity.sensible_audit(c,case,thermal,local_humidity,role)
    if solar is not None:
        auxiliary_heating += solar['pump_heating']
        auxiliary_dhw += solar['pump_dhw']
    auxiliary=auxiliary_heating+auxiliary_dhw+auxiliary_humidity
    electric_load=lights.sum(axis=0)+fan.sum(axis=0)+cool_delivery.sum(axis=0)+auxiliary+humidity_electric.sum(axis=0)
    electric_load+=local_humidity_inputs.get('electricity',0.)
    if supply is None and heating.carrier=='electricity':electric_load+=humidity_delivery.sum(axis=0)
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
    if solar is not None and 'store_electricity' in solar:
        electric_load += solar['store_electricity']
    other=np.array(services['other_electricity_kwh'])
    pv=c.pv.model_copy(deep=True)
    if reference:pv.capacity_kwp=0;pv.battery_kwh=0;pv.immersion_kw=0;pv.normative_production=None;pv.accounting_evidence=None;pv.grid_export_evidence=None;pv.battery_subsystem=None;pv.thermal_preheater=None
    # Dispatch CHP first. Its NET output is neither solar production nor
    # an input to a PV-only battery. Thermal preheat is zero in this route.
    dispatch=None if chp_profile is not None and renewable_ports is None else photovoltaic_dispatch(electric_load,other,useful_water.sum(axis=0),services['pv_irradiation_w_m2'],pv,array_inputs=services.get('pv_array_planes'))
    preheat=np.zeros(nh) if dispatch is None else np.array([r['preheat_delivered_kwh'] for r in dispatch['hourly']])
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
    keys=sorted(set([*(supply['carriers'] if supply is not None else [heating.carrier]),*(dhw_supply['carriers'] if dhw_supply is not None else [water.generator.carrier]),*humidity_carriers,'electricity','onsite_solar','ambient']))
    keys=sorted(set(keys)|local_humidity_inputs.keys())
    if fitout is not None:
        keys=sorted(set(keys).union(*(row.keys() for row in fitout['carriers'].values())))
    ledger={k:{u:np.zeros(nh) for u in USES} for k in keys}
    if cooling_heat_reuse is not None:
        ledger.setdefault('waste_heat_onsite',{u:np.zeros(nh) for u in USES})['dhw']+=utilized
    if cooling_heat_allocation is not None:
        waste=ledger.setdefault('waste_heat_onsite',{u:np.zeros(nh) for u in USES})
        waste['heating']+=(recovered_room_heat+recovered_header_heat).sum(axis=0)
        waste['dhw']+=recovered_dhw_heat
        for used in future_dhw_credits.values():waste['dhw']+=used
    if supply is not None:
        for carrier,values in supply['carriers'].items():
            ledger[carrier]['heating']+=values*(1-humidity_fraction)
            ledger[carrier]['humidity']+=values*humidity_fraction
        ledger['ambient']['heating']+=supply['ambient']*(1-humidity_fraction)
        ledger['ambient']['humidity']+=supply['ambient']*humidity_fraction
    else:
        ledger[heating.carrier]['heating']+=heat_delivery.sum(axis=0)
        ledger[heating.carrier]['humidity']+=humidity_delivery.sum(axis=0)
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
    ledger['electricity']['humidity']+=humidity_electric.sum(axis=0)+auxiliary_humidity
    for carrier,values in humidity_carriers.items():ledger[carrier]['humidity']+=values.sum(axis=0)
    for carrier,values in local_humidity_inputs.items():ledger[carrier]['humidity']+=values
    if supply is None and heating.kind=='heat_pump':
        ledger['ambient']['heating']+=(generator_need-humidity_generator_need).sum(axis=0)-heat_delivery.sum(axis=0)
        ledger['ambient']['humidity']+=humidity_generator_need.sum(axis=0)-humidity_delivery.sum(axis=0)
    if dhw_supply is None and water.generator.kind=='heat_pump':ledger['ambient']['dhw']+=dhw_to_generator.sum(axis=0)-dhw_delivery.sum(axis=0)
    if solar is not None:
        ledger['onsite_solar_thermal'] = {use: np.zeros(nh) for use in USES}
        ledger['onsite_solar_thermal']['heating'] = solar.get('ledger_solar_heating', solar['heating'])
        ledger['onsite_solar_thermal']['dhw'] = solar.get('ledger_solar_dhw', solar['dhw'])
        for carrier, values in solar.get('store_carriers', {}).items():
            carrier_book = ledger.setdefault(carrier, {use: np.zeros(nh) for use in USES})
            for use, series in values.items():
                carrier_book[use] += series
    chp_context=None;chp_pv_input=None
    if renewable_ports is not None:
        if chp_profile is not None:
            renewable_ports['native_CHP']=dict(physical=chp_probe,
                policy=active_systems.chp_national[role].model_dump(mode='json'))
        renewable_ports['before_PV_carrier_end_uses_kwh']={k:{u:v.tolist()for u,v in row.items()}for k,row in ledger.items()}
    if chp_profile is not None and renewable_ports is None:
        from . import penb_active_chp_bridge
        effective_active=active_systems.model_copy(update=dict(chp={**active_systems.chp,role:chp_profile}))
        chp_context=penb_active_chp_bridge.prepare(effective_active,role,case,thermal,services,
            chp_heat_request,ledger,other)
        chp_pv_input=deepcopy(chp_context['pv_input_ledger'])
        ledger={k:{u:np.asarray(v) for u,v in row.items()} for k,row in chp_pv_input.items()}
        other=np.asarray(chp_context['residual_nonEPB_load_kwh'])
        electric_load=sum(ledger['electricity'].values())
        dispatch=photovoltaic_dispatch(electric_load,other,useful_water.sum(axis=0),services['pv_irradiation_w_m2'],pv,array_inputs=services.get('pv_array_planes'))
    pv_accounting=None
    grid_export_accounting=None
    battery_accounting=None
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
        # Full coverage has share exactly one. Multiplying first can round
        # above the service load and leave a negative grid residual.
        share=np.divide(pv_regulated,electric_load,out=np.zeros(nh),where=electric_load>0)
        if np.any((share<0)|(share>1)):raise ArithmeticError('Podíl FVE musí být fyzicky mezi0a1.')
        for use,values in ledger['electricity'].items():
            onsite=values*share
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
    accounting['carrier_roles_in_existing_PENB_ledger']={k:('onsite_solar_heat' if k=='onsite_solar_thermal' else 'onsite_solar' if k=='onsite_solar' else 'environmental_heat' if k=='ambient' else 'grid_electricity' if k=='electricity' else 'fuel_or_heat_input') for k in ledger}
    accounting['national_delivered_index_is_not_automatically_grid_import']=True
    delivery=sum(carriers.values());uses_sum=sum(actual_uses.values())
    maximum=float(np.max(np.abs(delivery-uses_sum)))
    if maximum>1e-8:raise ArithmeticError('Dodané energie podle systémů a energonositelů se neshodují.')
    recover=(heat*(1/heating.emission_efficiency/heating.distribution_efficiency-1/heating.emission_efficiency)
        if room_emitter_input is None else room_emitter_input*(1/heating.distribution_efficiency-1))*heating.recoverable_distribution_fraction
    closed.penb_fitout_heat_water.dhw_room_recovery(recover,ids,water,losses_zone,shared_dhw,tank_losses,pipe_losses,
        detailed=detailed_water is not None)
    if fitout is not None:
        recover+=fitout['recovery']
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
    if solar is not None:
        for z, values in solar.get('recoverable_by_zone', {}).items():
            if z not in ids:
                raise ValueError('Společný solární zásobník odkazuje na neexistující tepelnou zónu.')
            recover[ids.index(z)] += values
    if chp_context is not None:
        for z,values in chp_context['physical']['recoverable_generation_gain_w_by_zone'].items():
            if z not in ids:raise ValueError('The CHP receiving room is absent from the native model.')
            recover[ids.index(z)]+=np.asarray(values)/1000
    zone_delivered=heat_share*supply['delivered'] if supply is not None else generator_need if heating.kind=='heat_pump' else heat_delivery
    if solar is not None:
        zone_delivered = zone_delivered+solar['heating_by_zone']
    by_zone={z:dict(heating_generator_input_kwh=float(heat_delivery[i].sum()),dhw_generator_input_kwh=float(dhw_delivery[i].sum()),
        heating_kwh=float(zone_delivered[i].sum()),
        cooling_kwh=float(cool_delivery[i].sum()),residential=services['zones'][z]['residential']) for i,z in enumerate(ids)}
    if cooling_heat_allocation is not None:
        for i,zid in enumerate(ids):
            by_zone[zid]['heating_kwh']+=float((recovered_room_heat[i]+recovered_header_heat[i]).sum())
            by_zone[zid]['reused_cooling_heat_kwh']=float((recovered_room_heat[i]+recovered_header_heat[i]).sum())
        for zid,used in future_dhw_credits.items():by_zone[zid]['reused_cooling_heat_DHW_kwh']=float(used.sum())
    if fitout is not None:
        for zid,rows in fitout['audit'].items():
            for service,row in rows.items():
                by_zone[zid][service+'_generator_input_kwh']+=row['generator_input_kwh']
            if 'heating' in rows:
                by_zone[zid]['heating_kwh']+=rows['heating']['generator_input_kwh']
    for zid, sources in local_heating.items():
        for source in sources.values():
            fuel = source['generator_input_kwh']
            if 'by_zone' not in source:
                allocation = {zid: fuel}
            elif fuel:
                flows = {receiver: row['room_heat_kwh'] + row['water_generator_output_kwh']
                    for receiver,row in source['by_zone'].items()}
                allocation = {receiver: fuel * heat/math.fsum(flows.values()) for receiver,heat in flows.items()}
            else:
                allocation = {}
            for receiver, value in allocation.items():
                by_zone[receiver]['heating_generator_input_kwh'] += value
                by_zone[receiver]['heating_kwh'] += value
    # Table 4 weights reference fuel and auxiliary electricity separately;
    # unlike classification, this vector intentionally excludes pumps from H/W.
    reference_accounting={k:float(v.sum()) for k,v in actual_uses.items()}
    reference_accounting['heating']-=float(auxiliary_heating.sum())
    reference_accounting['dhw']-=float(auxiliary_dhw.sum())
    reference_accounting['auxiliary']=float(auxiliary.sum())
    months=[];start=0
    from .penb_hourly import MONTH_HOURS
    for month,n in enumerate(MONTH_HOURS,1):
        end=start+n
        months.append(dict(month=month,delivered_kwh=float(delivery[start:end].sum()),nonrenewable_primary_kwh=float(primary[start:end].sum()),
            end_uses={k:float(v[start:end].sum()) for k,v in actual_uses.items()},carriers={k:float(v[start:end].sum()) for k,v in carriers.items()},
            carrier_end_uses_kwh={k:{u:float(v[start:end].sum()) for u,v in row.items()} for k,row in ledger.items()}));start=end
    hourly=[dict(hour_of_year=i+1,delivered_kwh=float(delivery[i]),nonrenewable_primary_kwh=float(primary[i]),
        **{k+'_kwh':float(v[i]) for k,v in actual_uses.items()},**dispatch['hourly'][i]) for i in range(nh)]
    if cooling_heat_reuse is not None:
        for row,reuse in zip(hourly,cooling_heat_reuse['hourly'],strict=True):row['cooling_heat_reuse']=reuse
    if cooling_heat_allocation is not None:
        for row,reuse in zip(hourly,cooling_heat_allocation['hourly'],strict=True):row['cooling_heat_allocation']=reuse
    shared_heating_plant = None
    if shared_fitout_heat:
        terminals = {zid: row['audit'] for zid, row in shared_fitout_heat.items()}
        useful_coil = math.fsum(row['annual']['coil_useful_heat_by_service_kwh']['heating']
            for row in ahu_result['zones'].values())
        ordinary_useful = float(heat.sum())
        useful_heating = useful_coil + ordinary_useful + math.fsum(row['useful_need_kwh'] for row in terminals.values())
        emission_input = useful_coil + ordinary_useful / heating.emission_efficiency + math.fsum(
            row['emission_input_kwh'] for row in terminals.values())
        source_output = float((source_generator_need - source_humidity_need).sum())
        physical_output = source_output + (solar_room_ports['store_output_kwh'] if solar_room_ports is not None else 0.)
        shared_heating_plant = dict(terminals_by_zone=terminals, source_boundary='building_heating_plant',
            coil_useful_heating_kwh=useful_coil, useful_heating_kwh=useful_heating,
            emission_input_kwh=emission_input, generator_output_need_kwh=source_output,
            generator_input_kwh=float(heat_delivery.sum()),
            emission_efficiency=useful_heating/emission_input if emission_input else None,
            distribution_efficiency=emission_input/physical_output if physical_output else None,
            **(dict(room_storage=solar_room_ports) if solar_room_ports is not None else {}))
        if solar_room_ports is not None and supply is not None and residential_coverage is None:
            source_outputs={sid:row['output'] for sid,row in supply['operating_series'].items()}
            total_output=sum(source_outputs.values())
            useful_at_header=useful_by_zone.sum(axis=0)
            if np.any((total_output<=0.) & (useful_at_header>1e-8)):
                raise ArithmeticError('Po odečtení zásobníku zůstala užitečná potřeba bez zdroje.')
            useful_per_output=np.divide(useful_at_header,total_output,out=np.zeros(nh),where=total_output>0.)
            solar_room_ports['central_useful_heat_by_source_kwh']={
                sid:float((output*useful_per_output).sum()) for sid,output in source_outputs.items()}
        if residential_coverage is not None:
            shared_heating_plant['residential_coverage'] = closed.penb_fitout_heat_water.residential_source_book(
                residential_coverage, ids, useful_by_zone, supply['operating_series'], 1. - humidity_fraction,
                useful_from_store=useful_from_store)
            if residential_coverage.bivalent_control_basis is not None:
                shared_heating_plant['residential_coverage']['bivalent_dispatch'] = (
                    closed.penb_fitout_heat_water.verify_bivalent_dispatch(
                        residential_coverage, c, supply['operating_series'],
                        dhw_operating_series=dhw_supply['operating_series'] if shared else None))
            if residential_coverage.shared_dhw is not None:
                central_useful_water = useful_water if useful_dhw_from_store is None else useful_water-useful_dhw_from_store
                water_coverage = closed.penb_fitout_heat_water.residential_source_book(
                    residential_coverage.shared_dhw, ids, central_useful_water, dhw_supply['operating_series'], 1.,
                    useful_from_store=useful_dhw_from_store)
                if water_store is not None:
                    water_coverage['integrated_store' if integrated else 'solar_store'] = water_store
                shared_heating_plant['residential_dhw_coverage'] = water_coverage
    answer=dict(selected_annual_cooling=cooling_result,annual_delivered_kwh=float(delivery.sum()),annual_nonrenewable_primary_kwh=float(primary.sum()),
        **(dict(renewable_source_ports=renewable_ports)if renewable_ports is not None else {}),
        **(dict(cooling_heat_reuse=cooling_heat_reuse) if cooling_heat_reuse is not None else {}),
        **(dict(cooling_heat_allocation=cooling_heat_allocation) if cooling_heat_allocation is not None else {}),
        **(dict(cooling_heat_storage=cooling_heat_storage) if cooling_heat_storage is not None else {}),
        **(dict(solar_service_handoff=solar_service_handoff) if solar_service_handoff is not None else {}),
        annual_primary_before_export_kwh=float(raw_primary.sum()),export_credit_kwh=float(credit.sum()),
        end_uses={k:float(v.sum()) for k,v in actual_uses.items()},carriers={k:float(v.sum()) for k,v in carriers.items()},
        carrier_end_uses_kwh={k:{u:float(v.sum()) for u,v in row.items()} for k,row in ledger.items()},
        primary_carrier_end_uses_kwh={k:{u:float(v.sum()) for u,v in row.items()} for k,row in primary_ledger.items()},
        iso52000_accounting_audit=accounting,
        **(dict(photovoltaic_accounting=pv_accounting) if pv_accounting is not None else {}),
        **(dict(photovoltaic_battery_subsystem=battery_accounting) if battery_accounting is not None else {}),
        **(dict(photovoltaic_grid_export=grid_export_accounting,
            net_primary_carrier_end_uses_kwh=penb_pv_export_project.net_annual_service_book(
                primary_ledger,float(primary.sum()))) if grid_export_accounting is not None else {}),
        auxiliary_by_end_use_kwh=dict(heating=float(auxiliary_heating.sum()),dhw=float(auxiliary_dhw.sum())),
        auxiliary_input_audit=auxiliary_audit,
        **(dict(fitout_heat_water_by_zone=fitout['audit']) if fitout is not None else {}),
        **(dict(shared_detailed_dhw=shared_dhw) if shared_dhw is not None else {}),
        **(dict(fitout_humidity_by_zone=local_humidity['audit'],
            fitout_local_humidity_delivered_kwh=math.fsum(float(values.sum()) for values in local_humidity_inputs.values()))
            if local_humidity and local_humidity['audit'] else {}),
        **(dict(fitout_humidity_coupling=local_humidity_coupling) if local_humidity_coupling is not None else {}),
        **(dict(fitout_shared_ahu_heating_plant=shared_heating_plant) if shared_heating_plant is not None else {}),
        **(dict(fitout_local_supplemental_heating=local_heating) if local_heating else {}),
        **(dict(fitout_shared_ahu_cooling_plants=shared_cooling_audit) if shared_cooling_audit else {}),
        **(dict(fitout_independent_cooling_by_zone=independent_fitout_cooling) if independent_fitout_cooling else {}),
        **(dict(reference_heating_input_audit=reference_heating_audit) if reference_heating_audit is not None else {}),
        seasonal_heat_pump_audit=seasonal_audit,reference_ventilation_fan_audit=reference_fan_audit,
        fuel_energy_output_basis='net_calorific_value',
        aggregate_fuel_basis_audit=dict(heating=heating_fuel_audit,dhw=water_fuel_audit),
        **(dict(stratified_dhw_store=dhw_supply['physical_book'],
            stratified_dhw_unallocated_generator_input_kwh=float(
                dhw_supply['generator_input'][dhw_to_generator.sum(axis=0)==0].sum()))
            if stratified is not None else {}),
        **(dict(combined_stratified_store=combined_book) if combined_book is not None else {}),
        **(dict(combined_store_heating_humidity_header=combined_humidity_header) if combined_humidity_header is not None else {}),
        dhw_aggregate_loss_audit=dict(pipe_loss_operation=water.pipe_loss_operation,
            pipe_operating_hours=int(pipe_active.sum()) if water.enabled else 0,
            annual_pipe_loss_kwh=float(pipe_losses.sum()) if detailed_water is None else None,
            annual_tank_loss_kwh=float(tank_losses.sum()),
            aggregate_pipe_replaced_by_detailed_network=detailed_water is not None,
            source_basis=water.pipe_loss_basis.model_dump(mode='json') if water.pipe_loss_basis else None),
        auxiliary_accounting='Included once in the served heating/DHW end use; auxiliary is a non-additive breakdown.',
        reference_primary_accounting_kwh=reference_accounting,carrier_factors={k:CZ_NREN[k] for k in carriers},
        **(dict(solar_thermal=solar['audit']) if solar is not None else {}),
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
        heating_source_dispatch=(dict(mode='shared_'+c.shared_heating_dhw_supply.service_priority if shared else c.heating_supply.dispatch,sources=supply['sources'],
            maximum_balance_error_kwh=supply['maximum_balance_error_kwh'],maximum_unmet_kwh=supply['maximum_unmet_kwh'],
            scope='EN15316-1 dedicated allocation; optional efficiency-point boiler or bounded EN15316-4-2 continuous electric modulation; other sources use declared performance, full Czech equipment acceptance remains open') if supply is not None and combined is None else None),
        verification_gaps=[
            'Úplné TZB podle všech příslušných částí EN 15316 nebylo možné ověřit, protože dílčí kotel a výslovné rozvody ještě nepokrývají všechny zdroje, sdílení, finální české ověření distribuce a souběh služeb.',
            'Započtení baterie a přebytkového předehřevu do platného PENB nebylo možné potvrdit, protože jejich řízení a české normové alokační volby nejsou doložené.'])
    if active_systems is not None:
        answer['active_systems_source_ports']=dict(role=role,design_sha256=technologies.network.digest(active_systems.model_dump(mode='json')),
            physical_input_sha256=penb_active_composition.physical_sha(case),services_sha256=technologies.network.digest(services),
            active_AHU=(dict(system_id=ahu_result['system_id'],source_profile_sha256=ahu_result['source_profile_sha256'],
                effective_profile_sha256=ahu_result['effective_profile_sha256'],source_book_sha256=technologies.network.digest(penb_active_composition.plain(ahu_result)),
                all_requested_states_met=ahu_result['all_requested_states_met'],requirements=ahu_result['requirements'],
                zones={z:{'annual':r['annual'],'unmet_hours':r['unmet_hours']} for z,r in ahu_result['zones'].items()}) if ahu_result else None),
            coil_source_results_sha256=technologies.network.digest(active_coils['source_records']),
            heating_coil_generator_need_kwh=float(active_coils['heating_need'].sum()),
            humidity_coil_generator_need_kwh=float(active_coils['humidity_heat_need'].sum()),
            coil_cooling_electricity_kwh=float(active_coils['cooling_electricity'].sum()),
            humidity_electricity_kwh=float(active_coils['humidity_electricity'].sum()),
            additional_ventilation_electricity_kwh=float(active_coils['ventilation_electricity'].sum()))
        if room_emitter_input is not None:
            coil_useful=np.zeros(nh)
            if detailed_ahu.selected(profile):
                coil_books=ahu_result['detailed_device_records'].values()
            elif profile.central_groups:
                group, = profile.central_groups
                coil_books=()
                device_rows=ahu_result['central_device_audit']['groups'][group.physical_device_id]
                coil_useful=np.array([row['served_heating_kwh'] for row in device_rows])
                distribution=active_systems.coil_supplies[role][0].heating_distribution_efficiency
                if not np.allclose(coil_useful/distribution,active_coils['heating_need'].sum(axis=0),
                        rtol=1e-12,atol=1e-10):
                    raise ArithmeticError('Požadavek větví musí odpovídat jedinému registru recirkulační VZT po jeho rozvodu.')
            else:
                coil_books=(zone['hourly'] for zone in ahu_result['zones'].values())
            for rows in coil_books:
                coil_useful += [row['coil_useful_heat_by_service_kwh']['heating'] for row in rows]
            room_useful=heat.sum(axis=0)
            room_emitted=room_emitter_input.sum(axis=0)
            room_source=room_emitted/heating.distribution_efficiency
            coil_source=active_coils['heating_need'].sum(axis=0)
            answer['heating_emission_audit']=emission_audit
            answer['shared_heating_plant']=dict(source_boundary='building_heating_plant',
                terminals_by_zone={},coil_useful_heating_kwh=float(coil_useful.sum()),
                useful_heating_kwh=float((room_useful+coil_useful).sum()),
                emission_input_kwh=float((room_emitted+coil_useful).sum()),
                generator_output_need_kwh=float(heating_request.sum()),
                generator_input_kwh=float(heat_delivery.sum()),
                emission_efficiency=float((room_useful+coil_useful).sum()/(room_emitted+coil_useful).sum())
                    if np.any(room_emitted+coil_useful) else None,
                distribution_efficiency=float((room_emitted+coil_useful).sum()/heating_request.sum())
                    if np.any(heating_request) else None)
            for i, row in enumerate(hourly):
                row.update(heating_room_need_kwh=float(room_useful[i]),
                    heating_room_emission_input_kwh=float(room_emitted[i]),
                    heating_room_generator_need_kwh=float(room_source[i]),
                    heating_ahu_coil_output_kwh=float(coil_useful[i]),
                    heating_ahu_generator_need_kwh=float(coil_source[i]),
                    heating_shared_generator_output_kwh=float(heating_request[i]),
                    heating_shared_generator_input_kwh=float(heat_delivery[:,i].sum()))
        if humidity_carriers:
            answer['active_systems_source_ports']['humidity_non_electric_carrier_inputs_kwh']={carrier:float(v.sum())for carrier,v in humidity_carriers.items()}
        if ahu_result is not None and ahu_result.get('post_AHU_distribution') is not None:
            answer['active_systems_source_ports']['active_AHU']['post_AHU_distribution']=deepcopy(ahu_result['post_AHU_distribution'])
        if detailed_ahu.selected(profile):
            from .penb_detailed_ahu_services import reporting_summary
            answer['active_systems_source_ports']['active_AHU']['detailed_distribution']=reporting_summary(profile,ahu_result)
            if shared_cooling:
                for device in profile.devices:
                    unit_id = device.physical_device_id
                    if (unit_id not in shared_cooling_audit or device.humidity_control == 'no_room_humidity_control'
                            or reference and unit_id not in shared_cooling.reference_humidity_units):
                        continue
                    rooms = {zid:ids.index(zid) for zid in sorted(device.air_room_ids())}
                    for i, (row, unit) in enumerate(zip(hourly, ahu_result['detailed_device_records'][unit_id], strict=True)):
                        room_needs = row.setdefault('ahu_cooling_humidity_room_needs', {})
                        room_needs.update({zid:dict(heating_kwh=float(heat[index, i]), cooling_kwh=float(cool[index, i]))
                            for zid, index in rooms.items()})
                        port = dict(
                            cooling_register_kwh=unit['coil_cooling_by_service_kwh'],
                            heating_register_kwh=unit['coil_useful_heat_by_service_kwh'],
                            humidity_reheat_source_output_kwh=unit['coil_useful_heat_by_service_kwh']['humidity']
                                / device.source.heating_distribution_efficiency,
                            steam_electricity_kwh=unit['steam_electricity_kwh'],
                            humidifier_pump_electricity_kwh=unit['humidifier_pump_electricity_kwh'],
                            steam_non_electric_carrier_inputs_kwh=unit.get('steam_non_electric_carrier_inputs_kwh', {}),
                            condensed_water_kg=unit['condensed_coil_water_kg'],
                            humidifier_water_kg=unit['generated_humidifier_water_kg'],
                            recipient_zone_ids=list(rooms),
                            shared_cooling_source=shared_cooling.hourly_balance(unit_id, i))
                        if device.recirculation is not None:
                            port['recirculation'] = unit['ducted_recirculation']
                            if (recovery := unit.get('heat_recovery')) is not None:
                                port['recirculation_heat_recovery'] = {key:recovery[key] for key in (
                                    'actual_core_supply_m3_h', 'actual_core_extract_m3_h',
                                    'selected_upstream_temperature_c', 'extract_after_recovery_temperature_c',
                                    'signed_recovered_sensible_heat_kwh', 'water_transfer_kg_h')}
                                if 'frost_preheater' in recovery:
                                    port['recirculation_heat_recovery'].update(
                                        actual_free_extract_recovery_sensible_heat_kwh=recovery['actual_free_extract_recovery_sensible_heat_kwh'],
                                        frost_preheater_electricity90_kwh=recovery['frost_preheater_electricity90_kwh'])
                                if 'rotor_auxiliary_electricity88a_kwh' in recovery:
                                    port['recirculation_heat_recovery'].update(
                                        rotor_auxiliary_electricity88a_kwh=recovery['rotor_auxiliary_electricity88a_kwh'],
                                        signed_recovered_latent_heat_kwh=recovery['signed_recovered_latent_heat_kwh'])
                                if 'pump_auxiliary_electricity88b_kwh' in recovery:
                                    port['recirculation_heat_recovery'].update(
                                        pump_auxiliary_electricity88b_kwh=recovery['pump_auxiliary_electricity88b_kwh'],
                                        actual_pump_part_load88b=recovery['actual_pump_part_load88b'])
                        row.setdefault('ahu_cooling_humidity_by_unit', {})[unit_id] = port
        if ahu_result is not None and 'recirculation_implementation_sha256'in ahu_result:
            from .penb_active_recirculation_main import reporting_summary
            answer['active_systems_source_ports']['active_AHU']['recirculation']=reporting_summary(active_systems.ahu[role],ahu_result,services)
        if active_coils.get('central_cooling_source_records'):
            answer['active_systems_source_ports']['central_cooling_sources']={ident:dict(
                source_records_sha256=technologies.network.digest(records),hours=len(records),
                physical_source_count=records[0].get('source_count', 1),
                allocated_branch_source_count=0,
                annual_electricity_kwh=math.fsum(r['total_electricity_kwh']for r in records),
                annual_source_extraction_kwh=math.fsum(r['removed_heat_kwh']for r in records),
                full_method_or_PENB_accepted=False)
                for ident,records in active_coils['central_cooling_source_records'].items()}
        answer['active_systems_design']=active_systems.model_dump(mode='json')
        if chp_context is not None:
            answer=penb_active_chp_bridge.finalize(answer,chp_context,chp_pv_input,ledger)
            for i,z in enumerate(ids):
                for use,source_need in [('heating',source_generator_need-source_humidity_need),('dhw',source_dhw_need)]:
                    q=np.asarray(chp_context['physical']['CHP_heat_by_service_kwh'].get(use,[0.]*nh))
                    weights=np.divide(source_need[i],source_need.sum(axis=0),out=np.zeros(nh),where=source_need.sum(axis=0)>0)
                    answer['zones'][z]['CHP_'+use+'_useful_output_kwh']=float((weights*q).sum())
    return answer
