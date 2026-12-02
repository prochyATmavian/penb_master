"""Source registration, physical solar ports and main building coupling."""
import copy
import hashlib
import json
import math
import numpy as np
from . import penb_solar_thermal_hourly as hourly


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def workflow(document, report):
    """Opt-in admission beside the frozen legacy adapter, as for active AHU.

    Only its exact old non-electric-renewables rejection can be handled. No
    other issue, physical source fact or normative gate is removed.
    """
    from . import penb
    raw=(penb.input_map(document).get('renewables',{}).get('value') or {}).get('solar_thermal')
    if raw is None:return report
    registered=hourly.System.model_validate(raw)
    selection(document,registered)
    result=copy.deepcopy(report);pending=[];handled=[]
    for row in result['engine']['unsupported_inputs']:
        if (row.get('group'),row.get('path'),row.get('kind'),row.get('reason'))==(
                'renewables','renewables.installed','engine',
                'Neelektrické OZE jsou doložené, ale pracovní adaptér zatím podporuje pouze FVE a elektrický předehřev.'):
            handled.append(row)
        else:pending.append(row)
    result['engine']['unsupported_inputs']=pending
    result['engine']['limitations']=[r for r in result['engine']['limitations']
        if not any(r.get('reason')==h['reason'] for h in handled)]
    result['solar_thermal_intake']=dict(system_sha256=digest(registered.model_dump(mode='json')),
        handled_legacy_engine_limits=handled,calculation_methods_accepted=False,can_issue=False)
    if result['building_inputs']['complete'] and not pending:
        from .penb_assessment_models import Assessment
        cfg=Assessment.model_validate(result['calculation']['draft'])
        result['calculation'].update(configuration=cfg.model_dump(mode='json'),ready_for_working_preview=True)
    return result


def source_configuration(document):
    from . import penb_workflow
    from .penb_assessment_models import Assessment

    if registered_system(document) is None:
        return penb_workflow.configuration(document)
    reviewed = workflow(document, penb_workflow.report(document))
    if not reviewed['calculation']['ready_for_working_preview']:
        raise ValueError('Zdrojová konfigurace se solární termikou není připravena k výpočtu.')
    return Assessment.model_validate(reviewed['calculation']['configuration'])


def registered_system(document):
    from . import penb
    record=penb.input_map(document).get('renewables',{})
    raw=(record.get('value') or {}).get('solar_thermal')
    registered=hourly.System.model_validate(raw) if raw is not None else None
    if registered is not None:
        if record.get('status') not in penb.ACCEPTED or not (record.get('value') or {}).get('installed'):
            raise ValueError('Solární systém musí být doložený a označený jako instalovaný v renewables.')
        if registered.project_connections is not None:
            from .penb_measures_proposals import _original_sources
            try:
                _original_sources(document,registered.project_connections.source_basis.sha256)
            except ValueError as error:
                raise ValueError('Rozdělení solárních odběrů vyžaduje ověřitelný původní podklad zapojení.') from error
    return registered


def selection(document, supplied):
    registered=registered_system(document)
    if registered is not None:
        if supplied is None or supplied.model_dump(mode='json')!=registered.model_dump(mode='json'):
            raise ValueError('Pipeline musí výslovně převzít právě doložený solar_thermal; nesmí jej vynechat ani změnit.')
    elif supplied is not None:
        raise ValueError('Nejprve doložte solar_thermal v renewables přes record_penb_inputs.')
    return registered


def _has_separate_dhw_store(configuration):
    return any(getattr(configuration,key,None) is not None
               for key in ('stratified_dhw_store','combined_stratified_store'))


def _validate_independent_dhw(configuration,system):
    connections=system.project_connections
    scope=getattr(getattr(configuration,'hot_water',None),'independent_scope',None)
    if (getattr(configuration,'stratified_dhw_store',None) is not None and getattr(configuration,'combined_stratified_store',None) is None
            and scope is not None and connections is not None and set(connections.dhw).isdisjoint(scope.zone_ids)):
        if system.method_a_store is not None:
            separate=configuration.stratified_dhw_store.layout
            solar=system.method_a_store.layout
            if solar.store.physical_store_id == separate.store.physical_store_id:
                raise ValueError('Samostatné soustavy TV nesmějí sdílet identifikátor fyzického zásobníku.')
            if ({row.physical_source_id for row in solar.heaters_in_priority_order}
                    & {row.physical_source_id for row in separate.heaters_in_priority_order}):
                raise ValueError('Samostatné soustavy TV nesmějí používat stejný zdroj ve dvou výkonových účtech.')
        return
    if _has_separate_dhw_store(configuration) and (
            not system.serve_heating or system.serve_dhw or system.method_a_store is not None):
        raise ValueError('Vrstvený zásobník TV lze kombinovat pouze s nezávislou solární termikou pro vytápění.')


def validate_project_connections(configuration, system):
    from .penb_future_fitout import reference_service

    zones = getattr(configuration,'zones',{})
    future = {service: {zid: design for zid, zone in zones.items()
              if (design := reference_service(zone, service)) is not None} for service in ('heating','dhw')}
    connections = system.project_connections
    scope = getattr(configuration.hot_water,'shared_detailed_scope',None)
    if scope is not None and (system.serve_dhw or scope.solar_store is not None):
        binding = scope.solar_store
        store = system.method_a_store
        owners = set(scope.existing_zone_ids) | set(scope.future_zone_ids)
        if (binding is None or store is None or connections is None or not system.serve_dhw
                or set(connections.dhw) != owners or connections.dhw_tank_is_fitout_storage
                or _has_separate_dhw_store(configuration)
                or configuration.hot_water.storage_l
                or binding.physical_store_id != store.layout.store.physical_store_id
                or not math.isclose(binding.volume_l,system.store.volume_l,rel_tol=0.,abs_tol=1e-8)):
            raise ValueError('Společná podrobná solární TV vyžaduje doložené odběry jediného fyzického zásobníku metody A.')
        water = configuration.hot_water
        if (water.hot_c,water.cold_c) != (system.hot_water_c,system.cold_water_c):
            raise ValueError('Společný solární zásobník a soustava TV musí mít shodné teploty teplé a studené vody.')
        if (configuration.dhw_distribution is not None) != (store.separate_circulation_basis is not None):
            raise ValueError('Společný solární zásobník vyžaduje doložené oddělení podrobného odběrového a cirkulačního portu.')
        recovery = scope.aggregate_recovery
        fraction = recovery.storage_recoverable_fraction if recovery is not None else 0.
        if (fraction != store.layout.store.recoverable_fraction
                or fraction and recovery.storage_zone_id != store.thermal_zone_id):
            raise ValueError('Společný solární zásobník vyžaduje stejnou zónu a podíl vratných ztrát pro referenční náhradu.')
    if connections is None:
        if any(future[use] and getattr(system,'serve_'+use) for use in future):
            raise ValueError('Solární termika pro budoucí službu vyžaduje doložené zóny odběru a hranici zásobníku.')
        return set(zones) if system.serve_dhw else set()
    for use in future:
        served = set(getattr(connections,use))
        if served-zones.keys():
            raise ValueError(f'{use}: solární přípojka odkazuje na neznámou zónu.')
    if any(not zones[zid].heating_enabled for zid in connections.heating):
        raise ValueError('Solární vytápění vyžaduje doložené vytápěné odběry.')
    water = set(connections.dhw)
    selected_water = water & future['dhw'].keys()
    integrated = system.method_a_store
    if integrated is not None:
        ordinary_available = zones.keys()-future['dhw'].keys() if configuration.hot_water.enabled else set()
        ordinary_connected = water-selected_water
        if not ordinary_connected and integrated.separate_circulation_basis is not None:
            raise ValueError('Oddělený solární zásobník nesmí přebírat podrobnou cirkulaci jiné soustavy TV.')
        if ordinary_connected and ordinary_connected != ordinary_available:
            raise ValueError('Integrovaný zásobník musí převzít buď všechny odběry společné stávající přípravy TV, nebo žádný.')
        storage_id = integrated.layout.store.physical_store_id
        if any(row.dhw_design.shared_storage is not None and row.dhw_design.shared_storage.id == storage_id
               for zid,row in future['dhw'].items() if zid not in selected_water):
            raise ValueError('Tentýž fyzický zásobník nesmí být současně integrovaný a oddělený.')
    if (bool(selected_water) != connections.dhw_tank_is_fitout_storage
            or (integrated is None and selected_water and selected_water != water)):
        raise ValueError('Budoucí solární TV vyžaduje doložené odběry jednoho zásobníku bez druhého účtu téže akumulace.')
    storage_ids = {zid: getattr(design.dhw_design.shared_storage,'id',None)
                   for zid,design in future['dhw'].items()}
    for zid in sorted(selected_water):
        design = future['dhw'][zid].dhw_design
        if ((design.hot_c,design.cold_c)!=(system.hot_water_c,system.cold_water_c)
                or not math.isclose(design.storage_l,system.store.volume_l,rel_tol=0.,abs_tol=1e-8)):
            raise ValueError(f'{zid}: solární TV vyžaduje shodné teploty a objem zásobníku.')
        shared_id = storage_ids[zid]
        if shared_id is not None and selected_water != {z for z,sid in storage_ids.items() if sid == shared_id}:
            raise ValueError('Solární zásobník musí převzít všechny doložené odběry téhož fyzického zásobníku.')
        if len(selected_water)>1 and shared_id is None:
            raise ValueError('Více solárních odběrů TV vyžaduje podíly téhož fyzického zásobníku.')
        if integrated is None:
            if design.storage_recovery_fraction:
                raise ValueError(f'{zid}: samostatný solární zásobník vyžaduje umístění bez vratné ztráty do zóny.')
        else:
            tank = integrated.layout.store
            recipient = design.shared_storage.ambient_zone_id if shared_id is not None else zid
            if ((shared_id is not None and shared_id != tank.physical_store_id)
                    or design.storage_recovery_fraction != tank.recoverable_fraction
                    or (tank.recoverable_fraction and recipient != integrated.thermal_zone_id)):
                raise ValueError(f'{zid}: skutečný a budoucí odběr musejí doložit tentýž zásobník a umístění vratných ztrát.')
    return water-selected_water


def project_handoff(configuration,system):
    from .penb_future_fitout import reference_service

    if system is None or (connections := system.project_connections) is None:
        return None
    scope=configuration.hot_water.shared_detailed_scope
    documented_future=set(scope.future_zone_ids) if scope is not None and scope.solar_store is not None else set()
    return dict(role='actual', time_step='hour', layout=system.layout,
        connections=connections.model_dump(mode='json'),
        service_origin_by_zone={use: {zid: ('future_on_documented_plant' if use=='dhw' and zid in documented_future
            else 'future_fitout' if reference_service(configuration.zones[zid],use) is not None else 'existing')
            for zid in getattr(connections,use)} for use in ('heating','dhw')},
        storage_volume_l=system.store.volume_l)


def validate(configuration, system, *, cooling_profiles=None, active_systems=None, measures_package=None):
    s=hourly.System.model_validate(system)
    _validate_independent_dhw(configuration,s)
    ordinary_water = validate_project_connections(configuration,s)
    if cooling_profiles or (active_systems is not None and (
            not (getattr(active_systems, 'ahu', {}).get('actual') or getattr(active_systems, 'chp', {}).get('actual'))
            or active_systems.local_generation or active_systems.local_generation_network
            or active_systems.cold_storage)):
        raise ValueError('Společné řízení solární termiky s touto skladbou aktivních soustav nebo chlazení vyžaduje vlastní model.')
    if measures_package is not None:
        from .penb_pipeline_measures import Package, apply
        safe_roots = {
            'constructions', 'surface_constructions', 'opening_constructions',
            'thermal_bridge_delta_u', 'detailed_thermal_bridges', 'element_shading',
            'fixed_shading_factor', 'whole_window_transmittance', 'solar_evidence',
            'ground_slabs', 'ground_basements', 'ground_assemblies',
        }
        if not isinstance(measures_package, Package) or getattr(active_systems, 'alternative_chp', None):
            raise ValueError('Soubor opatření mění hranici instalované solární soustavy. Doložte nové zapojení.')
        changed_roots = {change.path.split('.')[0] for change in measures_package.changes}
        if measures_package.chp_designs:
            if measures_package.solar_designs or changed_roots - safe_roots:
                raise ValueError('Souběžná změna kogenerace a další soustavy vyžaduje samostatné doložené zapojení.')
            from .penb_alternative_chp import independent_heating_solar
            independent_heating_solar(configuration, s, active_systems=active_systems)
        independent_dhw = s.serve_dhw and not s.serve_heating and s.method_a_store is None
        heat_roots = {'heating', 'seasonal_heat_pump_evidence'}
        allowed_roots = safe_roots | {'pv'} | (heat_roots if independent_dhw else set())
        if changed_roots - allowed_roots:
            raise ValueError('Soubor opatření mění hranici instalované solární soustavy. Doložte nové zapojení.')
        if changed_roots & (heat_roots | {'pv'}):
            changed = apply(configuration, measures_package)
        if changed_roots & heat_roots:
            district = changed.heating.kind == 'district' and 'seasonal_heat_pump_evidence' not in changed_roots
            original_evidence = configuration.seasonal_heat_pump_evidence
            changed_evidence = changed.seasonal_heat_pump_evidence
            pump = (configuration.heating.kind == changed.heating.kind == 'heat_pump'
                    and original_evidence is not None and changed_evidence is not None
                    and all(getattr(original_evidence, field) == getattr(changed_evidence, field)
                            for field in ('dhw_allocation', 'dhw_profile', 'hot_water', 'dhw_pump'))
                    and (s.collector.loop_location is None or s.collector.loop_location.code == 'OUT'))
            if (configuration.shared_heating_dhw_supply is not None
                    or changed.shared_heating_dhw_supply is not None or not (district or pump)):
                raise ValueError('Změna vytápění vyžaduje samostatný zdroj a nezávislou solární přípravu TV.')
        if 'pv' in changed_roots:
            changed_pv = changed.pv
            if (s.method_a_store is not None or changed_pv.immersion_kw or changed_pv.thermal_preheater is not None
                    or (changed_pv.battery_kwh and changed_pv.battery_subsystem is None)):
                raise ValueError('Opatření FVE vyžaduje samostatné elektrické zapojení bez sdíleného zásobníku nebo předehřevu.')
        if measures_package.solar_designs:
            from .penb_alternative_solar_thermal import validate_replacement
            validate_replacement(next(iter(measures_package.solar_designs.values())),s)
    if configuration.pv.immersion_kw or configuration.pv.thermal_preheater is not None:
        raise ValueError('Souběh solárního a elektrického předehřevu vyžaduje vlastní sdílený zásobník.')
    if configuration.pv.battery_kwh and configuration.pv.battery_subsystem is None:
        raise ValueError('Společná solární kniha vyžaduje zdrojově doložený battery_subsystem, nikoli výzkumný proxy zásobník elektřiny.')
    if getattr(configuration,'heating_emission',None) is not None or getattr(configuration,'heating_emissions_by_zone',None) is not None:
        from .penb_solar_service_handoff import require_emission
        require_emission(s,configuration,active_systems)
    elif s.service_handoff is not None:
        from .penb_solar_service_handoff import validate as validate_handoff
        validate_handoff(s,configuration,active_systems)
    if (s.serve_dhw and (s.project_connections is None or ordinary_water)) and (not configuration.hot_water.enabled or
        (configuration.hot_water.hot_c,configuration.hot_water.cold_c)!=(s.hot_water_c,s.cold_water_c)):
        raise ValueError('Solární TV musí odpovídat skutečné přípravě TV a stejným teplotám.')
    if s.method_a_store is not None:
        from .penb_solar_shared_store import require_project_attribution
        require_project_attribution(s,8760)
        if configuration.hot_water.enabled and (s.project_connections is None or ordinary_water) and configuration.hot_water.storage_l != 0:
            raise ValueError('Společná MethodA nahrazuje fyzický zásobník TV; souhrnný hot_water.storage_l musí být0, jinak by ztráty téhož zásobníku byly dvojí.')
        if any(len(v)!=8760 for v in s.method_a_store.available_fractions_hourly.values()):
            raise ValueError('PENB vyžaduje skutečný kalendář dostupnosti každého dohřevu o8760hodinách.')
        own=set(s.method_a_store.available_fractions_hourly)
        chp = None if active_systems is None else active_systems.chp.get('actual')
        if chp is not None and chp.system_id in own:
            raise ValueError('Kogenerační zdroj zásobníku nesmí mít podruhé výkonový rozpočet v navazující kogeneraci.')
        for supply in (configuration.heating_supply,configuration.shared_heating_dhw_supply,configuration.dedicated_dhw_supply):
            if supply is not None and any(source.id in own for source in supply.sources):
                raise ValueError('Zdroj dohřevu zásobníku nesmí mít podruhé výkonový rozpočet v jiném zdroji.')
    if configuration.solar_transposition=='noaa_isotropic_research' and configuration.solar_perez is None:
        raise ValueError('Solární termika vyžaduje zvolenou Perezovu transpozici, nikoli izotropní výzkumný přepočet.')
    return s


def context(configuration, system):
    s = validate(configuration, system)
    return dict(system=s, **collector_weather(configuration, s.collector))


def collector_weather(configuration, collector):
    from . import penb_climate,penb_solar,penb_solar_iso

    if configuration.solar_transposition == 'noaa_isotropic_research' and configuration.solar_perez is None:
        raise ValueError('Solární termika vyžaduje Perezovu transpozici.')
    climate = penb_climate.hourly()
    planes = {'collector': dict(azimuth_deg=collector.azimuth_deg, tilt_deg=collector.tilt_deg)}
    if configuration.solar_perez is None:
        transposed=penb_solar.mpo_perez(climate,planes)
        irradiance=transposed['planes']['collector']
        components=transposed['plane_components']['collector']
    else:
        explicit=configuration.solar_perez.model_copy(update=dict(planes={k:penb_solar_iso.Plane(**v) for k,v in planes.items()}))
        transposed=penb_solar_iso.calculate(explicit)
        components=transposed['planes']['collector']
        irradiance=components['total_w_m2']
    shading_audit={}
    if (shading := collector.distant_shading) is not None:
        from .penb_solar_weather import direct_shading
        from .penb_solar_shading import ObstacleCoefficient, annex_f_weighted_factor

        geometry=transposed['geometry']
        factors=direct_shading(shading,geometry['altitude_deg'],geometry['azimuth_north_clockwise_deg'])
        coefficient=ObstacleCoefficient(tuple(factors),'direct_component',
            'collector_distant_skyline','beam_and_circumsolar')
        corrected=annex_f_weighted_factor(components['direct_and_circumsolar_w_m2'],
            components['diffuse_w_m2'],coefficient)
        unshaded=irradiance
        irradiance=list(corrected['incident'].total_w_m2)
        shading_audit=dict(distant_shading=dict(
            source_basis=shading.source_basis.model_dump(mode='json'),
            geometry_sha256=digest(shading.model_dump(mode='json')),
            unshaded_irradiance_sha256=digest(unshaded),
            coefficient_basis='beam_and_circumsolar',
            czech_method_choice_verified=False,
            project_method_choice_verified=collector.distant_shading_selection_basis is not None,
            project_method_choice_basis=collector.distant_shading_selection_basis.model_dump(mode='json')
                if collector.distant_shading_selection_basis is not None else None,
            applicability='Collector-specific ISO52010-1 A.7/B.8 project choice; not the building-envelope C.5 operator or an inferred Czech national default.'))
    return dict(irradiance=irradiance,outdoor=[r['temperature_c'] for r in climate],
        source=dict(climate_sha256=penb_climate.EXPECTED_SHA256,plane=planes['collector'],
            transposition_method=transposed['method'],irradiance_sha256=digest(irradiance),**shading_audit))


def service_ports(ctx,configuration,thermal,services,generator_need,useful_water,dhw_to_generator,*,detailed_water=None,fitout=None):
    system = ctx['system']
    location = system.collector.loop_location
    room_c = None
    if location is not None and location.code != 'OUT':
        zone = location.heated_zone_id
        if zone not in services['zones'] or zone not in configuration.zones or not configuration.zones[zone].heating_enabled:
            raise ValueError('Umístění kolektorového okruhu vyžaduje existující vytápěnou zónu.')
        room_c = [row['zones'][zone]['air_temperature_c'] for row in thermal['hourly']]
    if system.project_connections is None:
        result = _service_ports(ctx,configuration,thermal,services,generator_need,useful_water,dhw_to_generator,room_c,detailed_water)
    else:
        result = _connected_service_ports(ctx,configuration,thermal,services,
            generator_need,useful_water,dhw_to_generator,room_c,detailed_water,fitout)
    if location is not None:
        audit = result['audit']
        ambient = hourly.loop_ambient(system.collector, np.asarray(ctx['outdoor']), room_c)
        recovery = np.zeros(len(ambient))
        loss = np.asarray([row['loop_loss_kwh'] for row in audit['hourly']])
        if location.code == 'HS':
            heating_need = generator_need.sum(axis=0)
            if system.project_connections is not None:
                active_room_heat = np.array([any(zone['power_w']>0. for zone in row['zones'].values())
                                             for row in thermal['hourly']])
                heating_need = (heating_need>0.) | active_room_heat
            recovery = np.where(heating_need > 0., loss, 0.)
            by_zone = result.setdefault('recoverable_by_zone', {})
            by_zone[zone] = by_zone.get(zone, 0.) + recovery
        if (recipient := location.unheated_zone_id) is not None:
            use = configuration.zones.get(recipient)
            if recipient not in services['zones'] or use is None or use.heating_enabled or use.cooling_enabled:
                raise ValueError('Příjemce ztrát NHS musí být modelovaná nevytápěná a nechlazená zóna.')
            by_zone = result.setdefault('recoverable_by_zone', {})
            by_zone[recipient] = by_zone.get(recipient, 0.) + loss
            audit['collector_loop_unheated_zone_transfer'] = dict(zone_id=recipient,
                signed_heat_kwh=loss.tolist(), annual_signed_heat_kwh=float(loss.sum()),
                direct_heated_zone_credit=False)
        audit['collector_loop_location_audit'] = dict(code=location.code,
            heated_zone_id=location.heated_zone_id, ambient_c=ambient.tolist(),
            recoverable_to_heated_zone_kwh=recovery.tolist(),
            annual_recoverable_to_heated_zone_kwh=float(recovery.sum()))
        audit['input_sha256'] = digest(dict(base=audit['input_sha256'], loop_ambient_c=ambient.tolist()))
    return result


def _connected_service_ports(ctx,configuration,thermal,services,heat,useful_water,water,room_c,detailed_water,fitout):
    system = ctx['system']
    connections = system.project_connections
    ids = list(services['zones'])
    mask_h = np.isin(ids,connections.heating)[:,None]
    mask_w = np.isin(ids,connections.dhw)[:,None]
    linked_heat, linked_water, linked_draw = (np.where(mask_h,heat,0.), np.where(mask_w,water,0.),
                                              np.where(mask_w,useful_water,0.))
    future_ports = fitout.get('solar_ports',{}) if fitout is not None else {}
    for zid, ports in future_ports.items():
        index = ids.index(zid)
        if 'heating' in ports:
            linked_heat[index] += ports['heating']['need']
        if 'dhw' in ports:
            linked_water[index] += ports['dhw']['need']
            linked_draw[index] += ports['dhw']['useful']
    result = _service_ports(ctx,configuration,thermal,services,linked_heat,linked_draw,linked_water,room_c,detailed_water)
    allocation = {}
    for use, original, mask in (('heating',heat,mask_h),('dhw',water,mask_w)):
        remaining = result['residual_'+use+'_by_zone']
        remaining += np.where(mask,0.,original)
        for zid, ports in future_ports.items():
            if use not in ports:
                continue
            index = ids.index(zid)
            port = ports[use]
            # The ordinary dispatch gets only the ordinary rows. Fitout keeps
            # its own upstream efficiency and downstream auxiliary devices.
            backup = remaining[index].copy()
            remaining[index] = 0.
            supplied = result[use+'_by_zone'][index]
            needed = port['need']
            if np.max(abs(supplied+backup-needed))>1e-8:
                raise ArithmeticError('Výstup zásobníku a záloha nedávají celou potřebu budoucí služby.')
            audit = fitout['audit'][zid][use]
            fuel = backup/audit['generation_efficiency']
            fitout['carriers'][use][audit['carrier']] += fuel
            audit.update(generator_input_kwh=float(fuel.sum()),generator_output_need_kwh=float(needed.sum()),
                external_backup_output_kwh=float(backup.sum()),
                solar_connection_basis=connections.source_basis.model_dump(mode='json'))
            allocation.setdefault(zid,{})[use] = dict(required_kwh=float(needed.sum()),
                backup_output_kwh=float(backup.sum()))
            if system.method_a_store is None:
                audit['solar_covered_kwh'] = float(supplied.sum())
                allocation[zid][use]['solar_kwh'] = audit['solar_covered_kwh']
            else:
                audit['integrated_store_output_kwh'] = float(supplied.sum())
                allocation[zid][use]['integrated_store_output_kwh'] = audit['integrated_store_output_kwh']
                if use == 'dhw':
                    audit['storage_loss_origin'] = 'integrated_solar_store'
                    allocation[zid][use]['integrated_store_useful_dhw_kwh'] = float(result['useful_dhw_by_zone'][index].sum())
    result['audit'].update(project_connections=connections.model_dump(mode='json'),future_service_ports=allocation)
    return result


def _service_ports(ctx,configuration,thermal,services,generator_need,useful_water,dhw_to_generator,room_c,detailed_water):
    s=ctx['system']; n=generator_need.shape[1]
    _validate_independent_dhw(configuration,s)
    if s.method_a_store is not None:
        from .penb_solar_shared_store import main_ports
        return main_ports(ctx,configuration,thermal,services,generator_need,useful_water,dhw_to_generator,heated_room_c=room_c,detailed_water=detailed_water)
    heat=generator_need.sum(axis=0) if s.serve_heating else np.zeros(n)
    # The solar buffer provides full-temperature water before the original
    # backup storage/network. Original pipe/tank losses and their zone shares
    # stay assigned to that downstream system, not erased by solar tapping.
    water=useful_water.sum(axis=0) if s.serve_dhw else np.zeros(n)
    result=hourly.calculate(s,heat,water,ctx['irradiance'],ctx['outdoor'],heated_room_c=room_c)
    h=np.array([r['heating_kwh'] for r in result['hourly']]);w=np.array([r['dhw_kwh'] for r in result['hourly']])
    # Substep summation may round one ulp above its original hour. Enforce
    # the physical port bound only within a floating-point error bound,
    # disclose the correction and reject any materially excessive output.
    eps=32*np.finfo(float).eps
    if np.any(h>heat+eps*np.maximum(1.,heat)) or np.any(w>water+eps*np.maximum(1.,water)):
        raise ArithmeticError('Solární výstup překročil původní potřebu služby.')
    roundoff=float(np.maximum(h-heat,0).sum()+np.maximum(w-water,0).sum())
    h=np.minimum(h,heat);w=np.minimum(w,water)
    h_remaining=1-np.divide(h,heat,out=np.zeros(n),where=heat>0)
    w_remaining=1-np.divide(w,water,out=np.zeros(n),where=water>0)
    residual_h=generator_need*h_remaining
    residual_w=(dhw_to_generator.copy() if _has_separate_dhw_store(configuration)
                else useful_water*w_remaining+(dhw_to_generator-useful_water))
    # All auxiliary input belongs once to the declared connected services.
    # Fixed annual useful-output shares are explicit; no auxiliary disappears
    # in a sunny no-tapping hour or when no solar heat is useful all year.
    total=float(h.sum()+w.sum())
    f=float(h.sum()/total) if total else (1. if s.serve_heating and not s.serve_dhw else 0.)
    pumps=np.array([r['pump_kwh']+r['controller_kwh'] for r in result['hourly']])
    result.update(source_binding=ctx['source'],main_assessment_integration=True,
        original_useful_DHW_kwh=float(useful_water.sum()),original_H_generator_need_kwh=float(generator_need.sum()),
        residual_H_generator_need_kwh=float(residual_h.sum()),residual_DHW_generator_need_kwh=float(residual_w.sum()),
        original_DHW_generator_need_kwh=float(dhw_to_generator.sum()),
        source_input_displacement_before_efficiency=True,original_tapping_and_downstream_losses_preserved=True,
        auxiliary_heating_fraction=f,auxiliary_allocation='Annual useful H/TV output shares; no-output plant to TV unless H-only.',
        maximum_port_roundoff_bound_kwh=roundoff,
        actual_only=True,reference_solar_system_installed=False,
        input_sha256=digest(dict(system=s.model_dump(mode='json'),heating=heat.tolist(),dhw=water.tolist(),climate=ctx['source'])))
    heating_by_zone=generator_need-residual_h
    if configuration is not None and configuration.combined_stratified_store is not None:
        result['heating_outlet_kwh_by_zone']={z:float(q.sum()) for z,q in zip(services['zones'],heating_by_zone,strict=True)}
    return dict(heating=h,dhw=w,heating_by_zone=heating_by_zone,
        dhw_by_zone=dhw_to_generator-residual_w,
        residual_heating_by_zone=residual_h,residual_dhw_by_zone=residual_w,
        pump_heating=pumps*f,pump_dhw=pumps*(1-f),audit=result)


def signed_recovery_zones(system):
    zones = set()
    store = system.method_a_store
    if store is not None and store.thermal_zone_id is not None:
        zones.add(store.thermal_zone_id)
    location = system.collector.loop_location
    if location is not None:
        if location.code == 'HS':
            zones.add(location.heated_zone_id)
        if location.unheated_zone_id is not None:
            zones.add(location.unheated_zone_id)
    return zones


def split_native_recovery(zone, gains, system):
    """Route net source heat the nonnegative mixture cannot represent to M2."""
    from .penb_signed_room_heat import Port, bind
    from .penb_thermal_store_acceptance import signed_gain_fraction
    values = np.asarray(gains, dtype=float)
    if not np.any(values) or zone['id'] not in signed_recovery_zones(system):
        return values
    preserve_ground = zone.get('ground_source_packages') is not None
    signed = values*1000 if preserve_ground else np.zeros(8760)
    for index in np.flatnonzero(values < 0.) if not preserve_ground else ():
        hour = zone['hours'][744+index]
        watts = float(values[index])*1000
        try:
            signed_gain_fraction(hour['internal_gains_w'],hour['internal_convective_fraction'],
                                 watts,zone['internal_convective_fraction'])
        except ValueError:
            signed[index] = watts
    if not np.any(signed):
        return values
    recipe = digest(system.model_dump(mode='json'))
    bind(zone,Port(
        method='source-owned-signed-room-system-heat-v1',
        source_basis=system.source_basis,physical_recipient_zone_id=zone['id'],role='actual',
        source_recipe_sha256=recipe,source_result_sha256=digest(dict(
            zone=zone['id'], recipe=recipe, net_room_exchange_w=signed.tolist())),
        calendar='hourly_nonleap_local_standard_time_no_DST',
        warmup='repeat_final_744_hours_of_same_year',
        convective_w=(.4*signed).tolist(),radiant_w=(.6*signed).tolist()))
    return np.where(signed != 0., 0., values)


def room_recovery_case(original,gains,configuration,system):
    if signed_recovery_zones(system):
        from .penb_solar_shared_store import recoverable_case
        return recoverable_case(original,gains,configuration,system=system)
    from .penb_assessment_calc import recoverable_case
    return recoverable_case(original,gains,configuration)


def coupled_systems(case,services,configuration,*,solar_context,is_reference=False,reference_purpose=None,progress=None):
    if is_reference or reference_purpose is not None:
        raise ValueError('Skutečná solární soustava nesmí přejít do české referenční budovy.')
    from . import epb_building,penb_solar_thermal_services
    from .penb_assessment_calc import recovery_audit
    gains={z.id:np.zeros(8760) for z in case.zones}
    for iteration in range(14):
        if progress:progress(iteration)
        current=room_recovery_case(case,gains,configuration,solar_context['system'])
        thermal=epb_building.calculate(current,include_hourly=True)
        systems=penb_solar_thermal_services.calculate(thermal,services,configuration,solar_context=solar_context)
        next_gains={z:np.array(systems['recoverable_zone_kwh'][z]) for z in gains}
        error=max(float(np.max(abs(next_gains[z]-gains[z]))) for z in gains)
        if error<1e-6:
            return dict(thermal=thermal,systems=systems,physical_input=current,
                internal_gain_recovery_audit=recovery_audit(case,current,gains),
                applied_recoveries_kwh={z:v.tolist() for z,v in gains.items()},
                recoverable_loss_iterations=iteration+1,maximum_recoverable_iteration_difference_kwh=error)
        gains=next_gains
    raise ArithmeticError('Solární a záložní zdroje s vratným teplem nedosáhly společného ustálení.')


def review(document,configuration,compiled,calculated,system):
    """Fresh selected source/feedback proof; never a normative approval."""
    return _review_selected(configuration, compiled, calculated, selection(document, system))


def _review_selected(configuration, compiled, calculated, selected):
    from . import penb_solar_thermal_services
    actual=calculated['cases']['actual']
    ctx=context(configuration,selected)
    if (raw_active := compiled.get('pipeline_active_systems')) is not None:
        from . import penb_active_systems, penb_active_composition as composition, penb_pipeline_services
        active = penb_active_systems.ActiveSystems.model_validate(raw_active)
        original = composition.normalize_active_base(compiled['actual'], active, compiled['services'], 'actual')
        expected = composition.physical_with_ports(original, actual['applied_ahu_result'],
                                                   actual['applied_recoveries_kwh'], configuration, solar_context=ctx)
        fresh_ahu = composition.predict_ahu(active, configuration, compiled['services'], expected,
                                            actual['thermal'], 'actual')
        fresh = penb_pipeline_services.calculate(actual['thermal'], compiled['services'], configuration,
            case=expected, active_systems=active, ahu_result=fresh_ahu, solar_context=ctx)
    else:
        fresh=penb_solar_thermal_services.calculate(actual['thermal'],compiled['services'],configuration,solar_context=ctx)
        expected=room_recovery_case(compiled['actual'],actual['applied_recoveries_kwh'],configuration,selected)
    book=digest(fresh)==digest(actual['systems'])
    physical=expected.model_dump_json()==actual['physical_input'].model_dump_json()
    matching=hashlib.sha256(expected.model_dump_json().encode()).hexdigest()==actual['thermal']['input_sha256']
    refs=all('solar_thermal' not in row['systems'] for key,row in calculated['cases'].items() if key.startswith('reference'))
    extra={}
    if selected.method_a_store is not None:
        from . import penb_solar_shared_reference
        checks={}
        for key,purpose in [('reference','classification'),('reference_requirement','requirement')]:
            if key not in calculated['cases']:continue
            row=calculated['cases'][key]
            if raw_active is not None and (purpose in active.ahu or purpose in active.chp):
                physical_ref = row['physical_input']
                fresh_ahu = composition.predict_ahu(active, configuration, compiled['services'],
                                                    physical_ref, row['thermal'], purpose)
                fresh_ref = penb_pipeline_services.calculate(row['thermal'], compiled['services'], configuration,
                    case=physical_ref, reference=True, reference_purpose=purpose, active_systems=active,
                    ahu_result=fresh_ahu, reference_solar_system=selected)
            else:
                fresh_ref=penb_solar_shared_reference.services(row['thermal'],compiled['services'],configuration,selected,purpose)
            checks[purpose]=digest(fresh_ref)==digest(row['systems'])
        refs=refs and bool(checks) and all(checks.values())
        extra['reference_physical_storage_books']=checks
    return dict(**extra,fresh_source_book_reproduced=book,exact_feedback_transform_verified=physical,
        thermal_input_identity_verified=matching,both_references_without_actual_solar=refs,
        verified=bool(book and physical and matching and refs),source_book_sha256=digest(fresh),
        normative_method_accepted=False,can_issue=False)
