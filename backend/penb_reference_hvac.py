"""Module 3 handoff for ventilation and cooling in the annual PENB pipeline."""

from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import penb_reference_ventilation
from .penb_future_fitout import active_terminal_assignments, detailed_terminal_connections
from .penb_project_adapter import reference_service_flows

if TYPE_CHECKING:
    from .epb_building import Building
    from .penb_active_systems import AHUProfile
    from .penb_pipeline_technologies import AnnualCooling

# Decree 264/2020, Annex 1 Table 1 (whole-building references), not Table 3.
COOLING_EER = 2.7
COOLING_DISTRIBUTION_INSIDE = .85
COOLING_DISTRIBUTION_OUTSIDE = 1.
COOLING_EMISSION = .85


@dataclass(frozen=True)
class RoleInput:
    role: str
    case: Building
    services: dict
    active_ahu: AHUProfile | None
    cooling_profile: AnnualCooling | None
    zone_rules: dict


def prepare(compiled, references, *, active_systems=None, cooling_profiles=None):
    """Bind the prepared physical and service inputs without solving any hour."""
    from .penb_fitout_active_humidity import routes as humidity_routes
    from .penb_future_fitout import raw_reference

    cases = {'actual': compiled['actual']}
    cases.update({role: row['case'] for role, row in references.items() if row is not None})
    profiles = cooling_profiles or {}
    if set(profiles) - cases.keys():
        raise ValueError('Chladicí profil patří nepoužité výpočtové roli.')
    if set(profiles) - {'actual'}:
        raise ValueError('Referenční chlazení používá přílohu 1 tabulku 1. Podrobný výrobkový profil patří hodnocené budově.')
    ahus = active_systems.ahu if active_systems is not None else {}
    if set(ahus) - cases.keys():
        raise ValueError('Aktivní VZT patří nepoužité výpočtové roli.')

    source_services = compiled['services']
    residential_heat = source_services.get('shared_ahu_residential_heating')
    role_inputs = {}
    for role, case in cases.items():
        ahu = ahus.get(role)
        terminal_assignments = active_terminal_assignments(source_services['zones'], ahu, role)
        humidity_graph, humidity_local = humidity_routes(source_services['zones'],ahu,case)
        if set(source_services.get('fitout_humidity_active_graph_required_zone_ids', ())) - humidity_graph:
            raise ValueError(f'{role}: propojené zóny s místní úpravou vlhkosti potřebují společný návrh VZT.')
        active_zones = {zone.zone_id: zone for zone in ahu.zones} if ahu else {}
        detailed_connections = detailed_terminal_connections(ahu)
        if detailed_connections is not None:
            active_zones = {zone_id: active_zones[zone_id] for zone_id in detailed_connections}
        if role == 'actual':
            shared_dispatch = {zid: rules['cooling'] for zid, rules in terminal_assignments.items()
                if rules.get('cooling', {}).get('generation_dispatch') is not None
                or rules.get('cooling', {}).get('storage_dispatch') is not None}
            if shared_dispatch:
                ports = ({d.physical_device_id: d.source for d in ahu.devices}
                    if detailed_connections is not None else
                    {p.zone_id: p for p in active_systems.coil_supplies[role]})
                for zid, rule in shared_dispatch.items():
                    owner = (rule['cooling_source_id'] if detailed_connections is not None
                             else rule.get('equipment_owner_zone_id', zid))
                    if owner not in ports or ports[owner].cooling_method != 'shared_hydronic_generation_dispatch':
                        raise ValueError(f'{zid}: registr VZT musí předat odběr doložené společné výrobě chladu.')
        exclusive_source_zones = source_services.get('fitout_ahu_heating_source_zones')
        if role == 'actual' and exclusive_source_zones:
            if detailed_connections is not None:
                has_heater = any(device.heating_coil is not None and supply
                    for zid in exclusive_source_zones
                    for device, _, supply in detailed_connections.get(zid, ()))
            else:
                supply_owners = {terminal_assignments.get(zid, {}).get('heating', {}).get('equipment_owner_zone_id', zid)
                    for zid in exclusive_source_zones}
                has_heater = any(getattr(active_zones.get(zid), 'heating_coil', None) is not None for zid in supply_owners)
            if not has_heater:
                raise ValueError('Skutečný zdroj vyhrazený pro VZT musí mít doložený ohřívač přívodního vzduchu.')
        central_groups = {zone_id: group for group in getattr(ahu, 'central_groups', None) or []
            for zone_id in group.room_ids}
        services = source_services if role == 'actual' else reference_service_flows(source_services)
        recovery_audit = ({} if role == 'actual' else
            references[role]['audit']['reference_ventilation_recovery_audit'])
        zone_rules = {}
        for zone in case.zones:
            zone_id = zone.id
            service = services['zones'][zone_id]
            residential = service['residential']
            cooling = zone.cooling_capacity_w > 0 and any(h.cooling_enabled for h in zone.hours)
            recovery = recovery_audit.get(zone_id, {})
            all_devices = {device.physical_device_id:device for device,_,_ in (detailed_connections or {}).get(zone_id,())}
            detailed_devices = [device for device in all_devices.values() if device.reference_recovery_design is not None]
            if recovery.get('mode') == 'detailed_hourly_air_treatment':
                if not detailed_devices or len(detailed_devices)!=len(all_devices) or any(
                        device.reference_recovery_design.source_basis.model_dump(mode='json')!=recovery['source_basis']
                        or device.reference_recovery_design.annual_heating_efficiency!=recovery['annual_heating_recovery_efficiency']
                        for device in detailed_devices):
                    raise ValueError(f'Reference {role}, zóna {zone_id}: podrobná VZT vyžaduje vlastní doloženou metodu ZZT a vyhláškový roční parametr.')
            elif detailed_devices:
                raise ValueError(f'Reference {role}, zóna {zone_id}: podrobný návrh ZZT nemá samostatnou referenční volbu v přípravě.')
            if (role != 'actual' and detailed_connections is None and 'humidity' in terminal_assignments.get(zone_id,{})
                    and recovery.get('mode') != 'active_hourly_air_treatment'):
                raise ValueError(f'Reference {role}, zóna {zone_id}: zbytková úprava vlhkosti vyžaduje vlastní hodinovou metodu přívodu.')
            if (role != 'actual' and detailed_connections is not None and zone_id in detailed_connections
                    and ((zone.reference_ventilation_recovery is not None and zone.reference_ventilation_recovery.sensible_efficiency>0)
                        or zone.ventilation_supply_profile is not None
                        or zone.passive_balanced_heat_recovery is not None)):
                raise ValueError(f'Reference {role}, zóna {zone_id}: podrobná VZT s koncovým zařízením potřebuje '
                    'vlastní hodinovou referenční metodu. Stávající pravidlo pro přívod nelze při předání vynechat.')
            group = central_groups.get(zone_id)
            recirculation = group.recirculation if group is not None else None
            fan_design = None
            if recovery.get('mode') == 'active_hourly_air_treatment':
                source = active_zones.get(zone_id)
                basis = getattr(source, 'reference_hourly_recovery_method_basis', None)
                if basis is None or basis.model_dump(mode='json') != recovery['source_basis']:
                    raise ValueError(
                        f'Reference {role}, zóna {zone_id}: chybí vlastní hodinový návrh aktivní VZT se stejným podkladem výpočtové metody.')
                if source.reference_annual_heating_recovery_efficiency != recovery['annual_heating_recovery_efficiency']:
                    raise ValueError(f'Reference {role}, zóna {zone_id}: roční parametr ZZT musí odpovídat tabulce 1.')
                if recirculation is not None:
                    fan_design = dict(nominal_flow_m3_h=recirculation.nominal_supply_flow_m3_h,
                        fan_count=recirculation.fan_count,
                        source_basis=recirculation.fan_product_basis.model_dump(mode='json'))
                elif group is not None and group.reference_fan_design is not None:
                    fan_design = group.reference_fan_design.model_dump(mode='json')
                else:
                    fan_design = recovery['fan_design']
                if fan_design is None:
                    raise ValueError(f'Reference {role}, zóna {zone_id}: doložte jmenovitý průtok a počet referenčních ventilátorů.')
            if detailed_devices:
                ventilation = 'detailed_hourly_air_treatment'
            elif zone_id in active_zones:
                ventilation = 'active_hourly_air_treatment'
            elif zone.ventilation_supply_profile is not None:
                ventilation = 'prescribed_supply_temperature'
            elif zone.passive_balanced_heat_recovery is not None:
                ventilation = 'passive_recovery_component'
            elif zone.reference_ventilation_recovery is not None:
                ventilation = 'annual_heating_coefficient'
            else:
                ventilation = 'outdoor_air'
            cooling_rule = None
            if role != 'actual':
                cooling_rule = 'residential_zero_delivery' if residential else (
                    'annex_1_table_1_if_used' if cooling or zone_id in active_zones else 'no_cooling')
            zone_rules[zone_id] = dict(
                ventilation=ventilation, mechanical=service.get('mechanical_ventilation', False),
                cooling_enabled=cooling, reference_cooling_rule=cooling_rule,
                **(dict(local_humidity_water_balance=dict(owner=('active_ahu_graph' if zone_id in humidity_graph
                    else 'standalone_room_or_local_network'), source_basis=raw_reference(service,'humidity')['source_basis']))
                    if zone_id in humidity_graph or zone_id in humidity_local else {}),
                **(dict(future_terminals_with_active_ahu=terminal_assignments[zone_id])
                    if zone_id in terminal_assignments else {}),
                **(dict(residential_heat_source_coverage=residential_heat)
                    if role == 'actual' and residential_heat and zone_id in residential_heat['residential_zone_ids'] else {}),
                **(dict(central_recirculation=dict(physical_device_id=group.physical_device_id,
                    flow_boundary=group.flow_boundary, outdoor_flow_basis='role_specific_mechanical_outdoor_air',
                    fan_flow_basis='total_supply_including_recirculation',
                    source_basis=recirculation.source_basis.model_dump(mode='json')))
                    if recirculation is not None else {}),
                **(dict(hourly_air_treatment_basis=recovery['source_basis'])
                    if recovery.get('mode') == 'active_hourly_air_treatment' else {}),
                **(dict(detailed_reference_recovery=dict(source_basis=recovery['source_basis'],
                    annual_heating_efficiency=recovery['annual_heating_recovery_efficiency'],
                    devices=[dict(physical_device_id=device.physical_device_id,
                        nominal_supply_flow_m3_h=device.supply_fan.nominal_flow_m3_h,
                        nominal_extract_flow_m3_h=device.extract_fan.nominal_flow_m3_h) for device in detailed_devices]))
                    if detailed_devices else {}),
                **(dict(reference_fan_design=fan_design) if fan_design is not None else {}),
                **(dict(annual_recovery_basis=zone.reference_ventilation_recovery.extract_temperature_basis)
                    if zone.reference_ventilation_recovery is not None else {}))
        role_inputs[role] = RoleInput(role, case, services, ahu, profiles.get(role), zone_rules)
    return role_inputs


def describe(role_inputs):
    """Compact preview of the handoff; full schedules stay in the native inputs."""
    return dict(
        time_step='hourly', time_step_seconds=3600, reporting_hours=8760,
        reference_rules=dict(
            source=penb_reference_ventilation.LAW_URL, locator='Příloha č. 1 tabulka 1 a odstavce 8–9',
            cooling=dict(eer=COOLING_EER, distribution_inside=COOLING_DISTRIBUTION_INSIDE,
                distribution_outside=COOLING_DISTRIBUTION_OUTSIDE, emission=COOLING_EMISSION,
                recovered_rejected_heat_kwh=0),
            ventilation=dict(sfp_max_per_fan_ws_m3=1500, regulation='continuous',
                annual_heating_recovery_residential=0., annual_heating_recovery_nonresidential=.30,
                moisture_recovery=.20)),
        roles={role: dict(zones=row.zone_rules,
            **{method: row.services[method+'_handoff'] for method in ('alternating_heat_pump','simultaneous_heat_pump')
                if method+'_handoff' in row.services})
            for role, row in role_inputs.items()},
    )
