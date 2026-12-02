"""Server-derived source ports shared by solver and fresh result review."""
from copy import deepcopy
import hashlib,math
import numpy as np
from . import penb_active_systems as designs
from . import penb_active_ahu_annual as ahu
from . import penb_active_ahu_models as ports
from . import penb_cooling_generation as generation
from . import penb_detailed_ahu_models as detailed
from . import penb_systems as closed

YEAR,WARMUP=8760,744


def plain(value):
    value_type=type(value)
    if value is None or value_type is str or value_type is bool or value_type is int or value_type is float:
        return value
    if hasattr(value,'model_dump'):return value.model_dump(mode='json')
    if isinstance(value,np.ndarray):return value.tolist()
    if isinstance(value,dict):return {k:plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [plain(v) for v in value]
    return value


def physical_sha(case):return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


def fan_book(configuration,services,*,reference=False,purpose=None):
    """The same closed per-fan function and reference design, not new math."""
    from .penb_reference_ventilation import fan_design_for
    result={}
    for zid,z in services['zones'].items():
        flow=z['mechanical_flow_m3_h'];rated=max(flow)
        design=fan_design_for(configuration,purpose=purpose,zone_id=zid) if reference else None
        if design is not None:
            if design.fan_count!=z['fan_count'] or any(q>design.nominal_flow_m3_h+1e-10 for q in flow):
                raise ValueError('The active-AHU fan exceeds its current sourced reference design.')
            rated=design.nominal_flow_m3_h
        result[zid]=[closed.per_fan_power_w(q,rated,z['fan_sfp_ws_m3'],reference=reference)*z['fan_count']/1000 for q in flow]
    return result


def validate_origin(active,configuration,compiled,role,base):
    for profile in [active.ahu.get(role),active.chp.get(role),getattr(active,'supply_ducts',{}).get(role)]:
        if profile is None:continue
        if profile.role!=role or profile.physical_input_sha256!=physical_sha(base):
            raise ValueError('An active-system design does not belong to the original compiled role.')
        if profile.services_sha256!=designs.digest(compiled['services']):
            raise ValueError('An active-system design does not belong to the original service input.')
    if role in active.ahu and detailed.selected(active.ahu[role]):
        from .penb_detailed_ahu_annual import validate_origin as validate_detailed_origin
        services = compiled['services']
        if role != 'actual':
            from .penb_project_adapter import reference_service_flows
            from .penb_reference_ventilation import zone_facts
            actual_devices=getattr(active.ahu.get('actual'),'devices',())
            actual_recovery_sources=tuple(device.heat_recovery.source_basis for device in actual_devices if device.heat_recovery is not None)
            cooling_only=(any(z.cooling_capacity_w>0 and any(h.cooling_enabled for h in z.hours) for z in base.zones)
                and not any(z.heating_capacity_w>0 and any(h.heating_enabled for h in z.hours) for z in base.zones))
            for device in active.ahu[role].devices:
                reference=device.reference_recovery_design
                if reference is None:
                    continue
                if device.heat_recovery is not None and device.heat_recovery.source_basis in actual_recovery_sources:
                    raise ValueError('Podrobný referenční výměník musí mít vlastní zdroj parametrů, oddělený od hodnoceného výrobku.')
                for terminal in device.network.terminals:
                    facts=zone_facts(configuration,purpose=role,zone_id=terminal.served_thermal_zone_id)
                    expected=None if cooling_only or facts is None else 0. if facts.residential else .30
                    if (facts is None or facts.detailed_hourly_air_treatment_basis!=reference.source_basis
                            or reference.annual_heating_efficiency!=expected):
                        raise ValueError('Podrobný referenční výměník nemá shodný zdroj a roční parametr pro obsluhovanou zónu.')
            services = reference_service_flows(services)
            from .penb_vzt_reference_partition import verify as verify_reference_partition
            verify_reference_partition(active.ahu[role],active.ahu.get('actual'),services['zones'])
        validate_detailed_origin(active.ahu[role],base,services)
    if role in active.ahu and not detailed.selected(active.ahu[role]):
        for item in active.ahu[role].zones:
            meta=compiled['services']['zones'].get(item.zone_id)
            if meta is None:raise ValueError('Active AHU names an absent native room.')
            expected=configuration.zones[item.zone_id].infiltration_air_changes*meta['volume_m3']
            if any(not math.isclose(q,expected,rel_tol=1e-12,abs_tol=1e-12) for q in item.unrecovered_flow_m3_h):
                raise ValueError('The active AHU unrecovered flow differs from the independently compiled infiltration.')
    if role in getattr(active,'supply_ducts',{}):
        network=active.supply_ducts[role]
        for path in [*network.paths,*(network.shared_trunks or [])]:
            for section in path.sections_in_flow_order:
                if section.destination_zone_id is not None and section.destination_zone_id not in {z.id for z in base.zones}:
                    raise ValueError('Přijímající místnost potrubí není v aktuálním fyzickém zadání.')


def predict_ahu(active,configuration,services,physical,thermal,role,*,reporting_thermal_cuts=None):
    profile=active.ahu.get(role)
    if profile is None:return None
    raw=profile.model_dump(mode='json');raw['physical_input_sha256']=physical_sha(physical)
    if role != 'actual':
        from .penb_project_adapter import reference_service_flows
        projected = reference_service_flows(services)
        if projected is not services:
            if profile.services_sha256 != designs.digest(services):
                raise ValueError('Referenční profil VZT neodpovídá původním soustavovým vstupům.')
            services = projected
            raw['services_sha256'] = designs.digest(services)
    from . import penb_fitout_active_humidity
    local_zones, standalone = penb_fitout_active_humidity.routes(services['zones'],profile,physical)
    local = penb_fitout_active_humidity.prepare(configuration,services,profile,role,zone_ids=local_zones)
    if local and role in getattr(active,'supply_ducts',{}):
        raise ValueError('Zbytková úprava vlhkosti po samostatném potrubí vyžaduje dosažený vodní stav přímo na terminálu. Použijte podrobný model sítě.')
    if detailed.selected(profile):
        from .penb_detailed_ahu_annual import calculate as calculate_detailed
        result=calculate_detailed(raw,case=physical,thermal=thermal,services=services,role=role,
            source_origin_profile_sha256=designs.digest(profile.model_dump(mode='json')),
            reporting_thermal_cuts=reporting_thermal_cuts,local_humidity=local)
        return _with_local_humidity_heat(result,configuration,services,thermal,role,local,standalone)
    current=ahu.AnnualAHU.model_validate(raw)
    fans=fan_book(configuration,services,reference=role!='actual',purpose=role if role!='actual' else None)
    if any(g.recirculation is not None or g.reference_fan_design is not None for g in profile.central_groups or []):
        from .penb_active_recirculation_main import fan_book as central_fan_book
        fans=central_fan_book(profile,fans,services,reference=role!='actual')
    reporting=dict(reporting_thermal_cuts=reporting_thermal_cuts) if reporting_thermal_cuts is not None else {}
    result=ahu.calculate(current,case=physical,thermal=thermal,services=services,role=role,
        fan_electricity_by_zone_kwh=fans,
        source_origin_profile_sha256=designs.digest(profile.model_dump(mode='json')),local_humidity=local,**reporting)
    if role in getattr(active,'supply_ducts',{}):
        from . import penb_ahu_duct_main
        source=active.supply_ducts[role]
        # The network and AHU share one effective role context. Their
        # independently declared original hashes were checked on admission.
        if source.services_sha256 != profile.services_sha256:
            raise ValueError('Potrubní síť a jednotka VZT vyžadují shodné původní soustavové vstupy.')
        network=source.model_copy(update={'physical_input_sha256':physical_sha(physical),
                                          'services_sha256':current.services_sha256})
        result=penb_ahu_duct_main.apply(result,network,physical=physical,thermal=thermal,services=services,
            source_origin_sha256=designs.digest(source.model_dump(mode='json')),
            altitude_by_zone={z.zone_id:z.site_altitude_m for z in profile.zones},central_groups=profile.central_groups)
    return _with_local_humidity_heat(result,configuration,services,thermal,role,local,standalone)


def _with_local_humidity_heat(result,configuration,services,thermal,role,local,standalone):
    if not local and not standalone:
        return result
    from . import penb_fitout_humidity
    from .penb_fitout_active_humidity import book
    result['local_humidity_zone_ids']=sorted(local)
    if standalone:
        feedback_services=dict(services,fitout_humidity_feedback_role=role)
        result['standalone_local_humidity']=plain(penb_fitout_humidity.calculate(configuration,thermal,feedback_services,
            reference=role!='actual',reference_purpose=role if role!='actual' else None,standalone_zone_ids=standalone))
    audit=book(configuration,result,role)['audit']
    result['local_humidity_room_heat']={zid: row['room_effects'] for zid,row in audit.items() if 'room_effects' in row}
    return result


def normalize_active_base(original,active,services,role):
    """Restore unrecovered physical flows before predicting active treatment."""
    from . import epb_building
    if role not in active.ahu:return original
    if role != 'actual':
        from .penb_project_adapter import reference_service_flows
        services = reference_service_flows(services)
    if detailed.selected(active.ahu[role]):
        from .penb_detailed_ahu_annual import normalize_base
        return normalize_base(original,active.ahu[role],services)
    raw=original.model_dump(mode='json');profiles={z.zone_id:z for z in active.ahu[role].zones}
    if role in getattr(active,'supply_ducts',{}):
        from .penb_ahu_duct_main import strip_own_room_ports
        strip_own_room_ports(raw,active.supply_ducts[role])
    for z in raw['zones']:
        p=profiles.get(z['id'])
        if p is None:continue
        if z.get('ground_source_packages') is not None:
            z.pop('active_ahu_supply', None)
            from .penb_active_ahu_models import ground_airflow_seed
            z['active_ground_airflow_seed'] = ground_airflow_seed(active.ahu[role], [
                float(mechanical+background) for mechanical,background in zip(
                    services['zones'][z['id']]['mechanical_flow_m3_h'],p.unrecovered_flow_m3_h)])
            continue
        for key in ['ventilation_heat_recovery','reference_ventilation_recovery',
                'ventilation_supply_profile','passive_balanced_heat_recovery','active_ahu_supply']:
            z[key]=None
        for n,h in enumerate(z['hours']):
            k=(n-WARMUP)%YEAR
            h['airflow_m3_h']=services['zones'][z['id']]['mechanical_flow_m3_h'][k]+p.unrecovered_flow_m3_h[k]
            h['mechanical_airflow_m3_h']=h['reference_ventilation_airflow_m3_h']=0.
    return epb_building.Building.model_validate(raw)


def physical_with_ports(original,ahu_result,gains,configuration,*,solar_context=None,role='actual'):
    """Rebuild only explicit supply ports and the closed gain transformation."""
    from . import epb_building,penb_internal_gains
    from . import penb_fitout_stove_buffer
    stove_buffers = penb_fitout_stove_buffer.indoor_recovery_designs(configuration) if role=='actual' else {}
    solar_rooms = set()
    if solar_context is not None:
        from .penb_solar_thermal_main import signed_recovery_zones, split_native_recovery
        solar_rooms = signed_recovery_zones(solar_context['system'])
    raw=original.model_dump(mode='json')
    local_heat={} if ahu_result is None else ahu_result.get('local_humidity_room_heat',{})
    for z in raw['zones']:
        if ahu_result is not None and ahu_result.get('post_AHU_distribution') is not None:
            from .penb_ahu_duct_main import bind_room_port
            bind_room_port(z,ahu_result['post_AHU_distribution'])
        supply=None if ahu_result is None else ahu_result['bound_supply_by_zone'].get(z['id'])
        if supply is not None:
            z['active_ahu_supply']=supply.model_dump(mode='json')
            if z.get('active_ground_airflow_seed') is None:
                for key in ['ventilation_heat_recovery','reference_ventilation_recovery',
                        'ventilation_supply_profile','passive_balanced_heat_recovery']:
                    z[key]=None
        if z['id'] in local_heat:
            from .penb_fitout_humidity_coupling import bind_room_heat
            from .penb_fitout_humidity import feedback_zones
            effect=local_heat[z['id']]
            bind_room_heat(z,feedback_zones(configuration)[z['id']],ahu_result['role'],
                effect['convective_w'],effect['radiant_w'])
        values = gains[z['id']]
        if z['id'] in solar_rooms:
            values = split_native_recovery(z,values,solar_context['system'])
        elif z['id'] in stove_buffers:
            values = penb_fitout_stove_buffer.route_negative_recovery(z,values,stove_buffers[z['id']])
        for n,h in enumerate(z['hours']):
            k=(n-WARMUP)%YEAR
            if supply is not None and z.get('active_ground_airflow_seed') is None:
                h['airflow_m3_h']=supply.eligible_flow_m3_h[k]+supply.unrecovered_flow_m3_h[k]
                h['mechanical_airflow_m3_h']=h['reference_ventilation_airflow_m3_h']=0.
            recovered=float(values[k])*1000
            if recovered<0:
                if configuration.pv.thermal_preheater is None and z['id'] not in solar_rooms:
                    raise ValueError('A signed sink needs its accepted thermal-store source.')
                from .penb_thermal_store_acceptance import signed_gain_fraction
                h['internal_convective_fraction']=signed_gain_fraction(h['internal_gains_w'],h['internal_convective_fraction'],recovered,z['internal_convective_fraction'])
            elif h['internal_convective_fraction'] is not None:
                h['internal_convective_fraction']=penb_internal_gains.with_recoverable(h['internal_gains_w'],h['internal_convective_fraction'],recovered)
            h['internal_gains_w']+=recovered
    return epb_building.Building.model_validate(raw)


def supply_difference(applied,fresh):
    if applied is None and fresh is None:return dict(temperature_k=0.,flow_m3_h=0.,direct_gain_w=0.,humidity_kg_kg=0.)
    if applied is None or fresh is None:return dict(temperature_k=1e10,flow_m3_h=1e10,direct_gain_w=1e10,humidity_kg_kg=1.)
    if set(applied['bound_supply_by_zone'])!=set(fresh['bound_supply_by_zone']):raise ValueError('AHU iteration changed the served room inventory.')
    fields={'temperature_k':'supply_temperature_c','flow_m3_h':'eligible_flow_m3_h','direct_gain_w':'additional_room_convective_gain_w'}
    answer={k:0. for k in fields};answer['humidity_kg_kg']=0.
    old_heat=applied.get('local_humidity_room_heat',{});new_heat=fresh.get('local_humidity_room_heat',{})
    if old_heat.keys()!=new_heat.keys():raise ValueError('Iterace změnila soupis místních vlhkostních zařízení s citelným tokem.')
    for zid,row in old_heat.items():
        for key in ('convective_w','radiant_w'):
            answer['direct_gain_w']=max(answer['direct_gain_w'],max(abs(x-y) for x,y in zip(row[key],new_heat[zid][key],strict=True)))
    local_zones=fresh.get('local_humidity_zone_ids',[])
    if applied.get('local_humidity_zone_ids',[])!=local_zones:
        raise ValueError('Iterace změnila zóny se zbytkovou úpravou vlhkosti.')
    for zid in local_zones:
        from .penb_fitout_active_humidity import room_water_rows
        a=room_water_rows(applied,zid);b=room_water_rows(fresh,zid)
        answer['humidity_kg_kg']=max(answer['humidity_kg_kg'],max(abs(
            x['actual_zone']['actual_humidity_ratio_kg_kg']-y['actual_zone']['actual_humidity_ratio_kg_kg'])
            for x,y in zip(a,b,strict=True)))
    for zid,a in applied['bound_supply_by_zone'].items():
        b=fresh['bound_supply_by_zone'][zid]
        for key,field in fields.items():answer[key]=max(answer[key],max(abs(x-y) for x,y in zip(getattr(a,field),getattr(b,field))))
        if (a.device_supply is None)!=(b.device_supply is None) or set(a.device_supply or ())!=set(b.device_supply or ()):
            raise ValueError('Iterace změnila jednotlivé fyzické přívody jednotek do zóny.')
        for ident,unit in (a.device_supply or {}).items():
            other=b.device_supply[ident]
            for key,field in (('temperature_k','temperature_c'),('flow_m3_h','flow_m3_h')):
                difference=max(abs(x-y) for x,y in zip(getattr(unit,field),getattr(other,field),strict=True))
                answer[key]=max(answer[key],difference)
        if (a.recirculated_flow_m3_h is None)!=(b.recirculated_flow_m3_h is None):
            raise ValueError('Iterace nesmí měnit přítomnost fyzické recirkulační soustavy.')
        if a.recirculated_flow_m3_h is not None:
            answer['flow_m3_h']=max(answer['flow_m3_h'],max(abs(x-y) for x,y in zip(a.recirculated_flow_m3_h,b.recirculated_flow_m3_h)))
        answer['humidity_kg_kg']=max(answer['humidity_kg_kg'],max(abs(x['supply_humidity_ratio_kg_kg']-y['supply_humidity_ratio_kg_kg']) for x,y in zip(applied['zones'][zid]['hourly'],fresh['zones'][zid]['hourly'])))
    ad=applied.get('post_AHU_distribution');bd=fresh.get('post_AHU_distribution')
    if (ad is None)!=(bd is None):raise ValueError('Iterace nesmí měnit fyzickou přítomnost potrubní sítě.')
    if ad is not None:
        if set(ad['room_heat_w'])!=set(bd['room_heat_w']):raise ValueError('Iterace změnila přijímající místnosti potrubí.')
        for zid,row in ad['room_heat_w'].items():
            for key in ('convective_w','radiant_w'):
                answer['direct_gain_w']=max(answer['direct_gain_w'],max(abs(a-b) for a,b in zip(row[key],bd['room_heat_w'][zid][key])))
    return answer


def coil_service_electricity(record, electricity, needs):
    split = record.get('coil_service_electricity_kwh')
    if split is not None:
        if not math.isclose(math.fsum(split.values()),electricity,rel_tol=1e-12,abs_tol=1e-10):
            raise ArithmeticError('Přiřazení elektřiny registru službám nezachovalo fyzický odběr.')
        return split
    if (allocation := record.get('shared_cooling_allocation')) is not None:
        # Consume the plant's split after the common generator calculation.
        cooling = allocation['ahu_cooling_input_kwh']
        return dict(cooling=cooling, humidity=electricity-cooling)
    total = math.fsum(needs.values())
    return ({use:electricity*need/total for use,need in needs.items()} if total else dict(cooling=electricity,humidity=0.))


def coil_energy_ports(active,ahu_result,physical,services,role,*,shared_cooling=None):
    ids=list(services['zones']);zeros=lambda:np.zeros((len(ids),YEAR))
    result=dict(heating_need=zeros(),humidity_heat_need=zeros(),cooling_electricity=zeros(),
        humidity_electricity=zeros(),ventilation_electricity=zeros(),source_records={})
    if ahu_result is None:return result
    source_calculator=_coil_cooling_source
    if shared_cooling:
        from functools import partial
        source_calculator=partial(shared_cooling.source,_coil_cooling_source)
    if detailed.selected(active.ahu[role]):
        from .penb_detailed_ahu_services import coil_energy_ports as detailed_coil_ports
        return detailed_coil_ports(active,ahu_result,physical,services,role,source_calculator=source_calculator,
            reference_humidity_units=shared_cooling.reference_humidity_units if shared_cooling else ())
    supplies={p.zone_id:p for p in active.coil_supplies[role]}
    current_physical_sha=physical_sha(physical);current_services_sha=designs.digest(services)
    from . import penb_active_central_ahu as central
    central_cooling,central_source=central.cooling_source_ports(active,ahu_result,physical,services,role,
        source_calculator=source_calculator,current_physical_sha=current_physical_sha,current_services_sha=current_services_sha)
    if central_source:result['central_cooling_source_records']=central_source
    for zid,row in ahu_result['zones'].items():
        p=supplies[zid];i=ids.index(zid);records=[]
        for n,h in enumerate(row['hourly']):
            result['heating_need'][i,n]=h['coil_useful_heat_by_service_kwh']['heating']/p.heating_distribution_efficiency
            result['humidity_heat_need'][i,n]=h['coil_useful_heat_by_service_kwh']['humidity']/p.heating_distribution_efficiency
            result['humidity_electricity'][i,n]=h['steam_electricity_kwh']+h['humidifier_pump_electricity_kwh']
            result['ventilation_electricity'][i,n]=h['auxiliary_ventilation_electricity_kwh']
            needs=h['coil_cooling_by_service_kwh'];total=math.fsum(needs.values())
            # Coil exchange is already an AHU port, not a room emission load
            # (EN16798-9 Eq9/10). A second terminal emission loss is forbidden.
            if p.cooling_emission_efficiency!=1.:
                raise ValueError('AHU coil exchange must not receive a second room-emission loss factor.')
            source_need=total/p.cooling_distribution_efficiency
            if zid in central_cooling:
                entry=central_cooling[zid][n];electrical=entry['allocated_electricity_kwh'];record=entry
            else:
                electrical,record=source_calculator(p,active=active,physical=physical,role=role,zid=zid,n=n,h=h,
                    total=total,source_need=source_need,current_physical_sha=current_physical_sha,current_services_sha=current_services_sha)
            split = coil_service_electricity(record,electrical,needs)
            result['cooling_electricity'][i,n]=split['cooling']
            result['humidity_electricity'][i,n]+=split['humidity']
            records.append(record)
        result['source_records'][zid]=records
    return result


def _coil_cooling_source(p,*,active,physical,role,zid,n,h,total,source_need,current_physical_sha,current_services_sha,
        generator_outlet_c=None, compressor_id=None):
    if p.cooling_method=='shared_hydronic_generation_dispatch':
        raise ValueError('Společný chladič VZT vyžaduje doložené zapojení zdrojů a hodinové rozdělení odběru.')
    if p.cooling_method=='absent_no_cooling_or_dehumidification':
        if source_need:raise ValueError('The AHU requests cooling/dehumidification without an installed cooling source.')
        electrical=0.;record=dict(method=p.cooling_method,removed_heat_kwh=0.,total_electricity_kwh=0.)
    elif p.cooling_method=='CZ-reference-constant-EER':
        electrical=source_need/2.7
        controls=math.fsum(p.external_cooling_controls.control_powers_kw)*p.external_cooling_controls.controls_operation_fraction
        electrical+=controls
        record=dict(method=p.cooling_method,removed_heat_kwh=source_need,total_electricity_kwh=electrical)
    else:
        outdoor=physical.zones[0].hours[WARMUP+n]
        fluid=generator_outlet_c if generator_outlet_c is not None else h.get('cooling_request_details',{}).get('actual_fluid_inlet_c')
        if source_need and fluid is None:raise ValueError('The cooling source lacks the actual attained coil-fluid boundary.')
        request=dict(zone_id=zid,hour=n+1,current_coil_need=total)
        if generator_outlet_c is not None:
            request.update(generator_extraction_kwh=source_need,generator_outlet_c=generator_outlet_c)
        record=generation.calculate(generation.GenerationInterval(method=generation.METHOD,
            method_selection_basis=p.source_basis,system_id=compressor_id or zid+'-AHU-cooling',role=role,
            physical_input_sha256=current_physical_sha,services_sha256=current_services_sha,
            period_id=active.ahu[role].period_id,calendar=active.ahu[role].calendar,hour_of_year=n+1,interval_seconds=3600,
            network_request_sha256=designs.digest(request),
            compressor=p.cooling_source,operating=generation.OperatingInterval(source_basis=p.source_basis,
                dispatch_basis=p.cooling_control_basis,operation_basis=p.cooling_control_basis,
                ambient_dry_bulb_c=outdoor.temperature_c,required_generator_outlet_c=fluid if fluid is not None else p.cooling_source.rated_evaporator_outlet_c,
                assigned_before_operation_kwh=source_need,assignment_boundary='generator_extraction_before_single_f_op_multiplier_not_delivered_room_energy',
                operation_fraction=1. if source_need else 0.,free_cooling='absent',heat_reuse='absent',source_count=1),
            auxiliary=p.external_cooling_controls))
        electrical=record['total_electricity_kwh']
        if source_need and record['requested_outlet_attained'] is not True:raise ValueError('Cooling generator cannot attain its required coil boundary.')
    return electrical,record
