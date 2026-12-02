"""Hourly local moisture control for an as-yet unspecified zone fitout."""
import math

import numpy as np

from . import penb_air_properties, penb_climate, penb_fitout_moisture_network, penb_fitout_supply_moisture, penb_moisture, penb_profiles
from .penb_future_fitout import LAW, raw_reference, reference_service


EFFICIENCY = {'humidification': .70, 'dehumidification': .65}
YEAR = 8760
WARMUP = 744


def selected(configuration):
    return {zid: row for zid,use in configuration.zones.items()
            if (row:=reference_service(use,'humidity')) is not None}


def feedback_zones(configuration):
    return {zid:row.humidity_design for zid,row in selected(configuration).items()
            if row.humidity_design.room_effects is not None}


def active_zones(configuration):
    return {zid:row for zid,row in selected(configuration).items() if row.humidity_design.shares_active_ahu}


def profile_operands(zone_id,use,profile,*,conditioned,with_active_graph=False):
    design=reference_service(use,'humidity').humidity_design
    active=design.shares_active_ahu
    if not conditioned or use.mechanical_ventilation!=(design.ventilation_moisture is not None or active) or (
            not active and not with_active_graph and use.pressure_infiltration is not None):
        raise ValueError(f'{zone_id}: místní úprava vlhkosti vyžaduje upravovanou zónu s přirozeným větráním nebo doloženým nuceným přívodem.')
    low=[h['rh_min_percent'] if design.humidification_carrier is not None else None for h in profile['hours']]
    high=[h['rh_max_percent'] if design.dehumidification_carrier is not None else None for h in profile['hours']]
    generation=[h['moisture_g_h_m2'] for h in profile['hours']]
    if ((design.humidification_carrier is not None and all(x is None for x in low))
            or (design.dehumidification_carrier is not None and all(x is None for x in high))
            or any(x is None or x<0 for x in generation)):
        raise ValueError(f'{zone_id}: normový profil musí doložit příslušné meze vlhkosti a měrnou produkci vody.')
    return low,high,generation


def validate_configuration(configuration):
    zones=selected(configuration)
    if not zones:
        return zones
    natural={zid for zid,record in zones.items() if record.humidity_design.ventilation_moisture is None
        and not record.humidity_design.shares_active_ahu}
    for settings in (configuration.reference_ventilation_supply_profiles,
                     configuration.reference_passive_balanced_heat_recovery):
        if settings and any(natural&role.keys() for role in settings.values()):
            raise ValueError('Referenční nucený přívod nelze spojit s místní úpravou při přirozeném větrání.')
    return zones


def _request(zid,spec,zone,thermal,outdoor_x,air,minimum,maximum,internal,*,extra_supply=0.,controlled):
    outside=zone['outdoor_flow_m3_h']
    infiltration=zone['infiltration_flow_m3_h']
    if len(outside)!=YEAR or (spec.ventilation_moisture is None and any(zone['mechanical_flow_m3_h'])):
        raise ValueError(f'{zid}: doložte úplný průtok venkovního vzduchu.')
    material=spec.material_absorption_kg_h
    density=air['density_kg_m3']
    hours=[dict(air_temperature_c=thermal['hourly'][i]['zones'][zid]['air_temperature_c'],
        minimum_relative_humidity_percent=minimum[i],maximum_relative_humidity_percent=maximum[i],
        internal_moisture_kg_h=internal[i],material_absorption_kg_h=material[i] if material is not None else 0.,
        supplies=[dict(id='outdoor',dry_air_mass_flow_kg_h=(outside[i]+infiltration+extra_supply)*density,
            humidity_ratio_kg_kg=outdoor_x[i])]) for i in range(YEAR)]
    return penb_moisture.Request(method='ISO52016-1:2017-6.5.14-one-zone-moisture',
        scope='untreated_air_balanced_dry_mass_no_surface_condensation',source_basis=spec.source_basis,
        air_volume_m3=zone['volume_m3'],initial_humidity_ratio_kg_kg=spec.initial_humidity_ratio_kg_kg,
        reference_dry_air_density_kg_m3=density,physical_constants_basis=air['source_basis'],
        control='ideal_room_humidity' if controlled else 'free_floating',warmup_hours=WARMUP,hours=hours[-WARMUP:]+hours)


def calculate(configuration,thermal,services,*,reference,reference_purpose=None,standalone_zone_ids=None):
    zones=validate_configuration(configuration)
    if not zones:
        return None
    if standalone_zone_ids is not None:
        if not standalone_zone_ids <= zones.keys() - active_zones(configuration).keys():
            raise ValueError('Oddělená vlhkostní bilance smí převzít pouze místní zařízení bez aktivního přívodu.')
        zones={zid:row for zid,row in zones.items() if zid in standalone_zone_ids}
        if any(raw_reference(services['zones'][zid],'humidity') != row.model_dump(mode='json')
               for zid,row in zones.items()):
            raise ValueError('Oddělená vlhkostní bilance neodpovídá předaným místním zařízením.')
    elif active_zones(configuration):
        raise ValueError('Zbytková úprava vlhkosti vyžaduje vypočtený přívod a vodní bilanci aktivní VZT.')
    role=reference_purpose if reference else 'actual'
    feedback={zid:row.humidity_design for zid,row in zones.items() if row.humidity_design.room_effects is not None}
    if feedback and (role is None or services.get('fitout_humidity_feedback_role')!=role):
        raise ValueError('Citelné teplo úpravy vlhkosti vyžaduje propojený hodinový výpočet teplot a vlhkosti.')
    climate=penb_climate.hourly()
    outdoor_x=[penb_moisture.humidity_ratio(hour['temperature_c'],hour['relative_humidity_percent'],101325.)
               for hour in climate]
    air=penb_air_properties.calculate(configuration.air_properties)
    density=air['density_kg_m3']
    if len(thermal['hourly'])!=YEAR:
        raise ValueError('Místní úprava vlhkosti vyžaduje úplné normové hodinové teploty.')
    network=services.get('fitout_humidity_network')
    passive=penb_fitout_moisture_network.passive_designs(zones)
    states={**{zid:record.humidity_design for zid,record in zones.items()},**passive}
    mechanical={zid:spec for zid,spec in states.items() if spec.ventilation_moisture is not None}
    directed=configuration.directed_airflow
    if network is not None:
        penb_fitout_moisture_network.verify_topology(network,thermal)
        if set(network['incoming'])!=set(zones)|set(passive):
            raise ValueError('Tepelná vlhkostní síť musí doložit všechny aktivní i pasivní zóny.')
    elif mechanical or passive or any(link['flow_m3_h'] and (link['zone_a'] in zones or link['zone_b'] in zones)
                        for link in thermal.get('air_links',[])) or (directed is not None and (
                            any(link.source_zone in zones or link.target_zone in zones for link in directed.transfers)
                            or any(directed.outdoor_supply_m3_h.get(zid) or directed.outdoor_exhaust_m3_h.get(zid) for zid in zones))):
        raise ValueError('Pro proudění do sousedních místností chybí doložená společná vlhkostní síť.')
    supplies={zid:penb_fitout_supply_moisture.bind(configuration,zid,spec,services['zones'][zid],thermal,role)
              for zid,spec in mechanical.items()}
    extra=network['outside_in_m3_h'] if network is not None else {}
    requests={};profiles={}
    for zid,record in zones.items():
        spec=record.humidity_design
        use=configuration.zones[zid]
        profile=penb_profiles.expand(use.profile_id)
        profiles[zid]=profile
        low,high,generation=profile_operands(zid,use,profile,conditioned=True)
        zone=services['zones'][zid]
        requests[zid]=_request(zid,spec,zone,thermal,outdoor_x,air,low,high,
            [value*zone['area_m2']/1000 for value in generation],extra_supply=extra.get(zid,0.),controlled=True)
    for zid,spec in passive.items():
        zone=services['zones'][zid]
        internal=spec.internal_moisture_kg_h
        if internal is None:
            profile=penb_profiles.expand(configuration.zones[zid].profile_id)
            generation=[h['moisture_g_h_m2'] for h in profile['hours']]
            if any(value is None or value<0 for value in generation):
                raise ValueError(f'{zid}: doložte hodinovou produkci vody pasivní zóny.')
            internal=[value*zone['area_m2']/1000 for value in generation]
        requests[zid]=_request(zid,spec,zone,thermal,outdoor_x,air,[None]*YEAR,[None]*YEAR,internal,
            extra_supply=extra[zid],controlled=False)
    network_audit=None
    if network is not None:
        balances,network_audit=penb_fitout_moisture_network.calculate(requests,network,density,mechanical_supplies=supplies)
        if supplies:
            network_audit['moisture_supplies_by_zone']={zid:dict(**supply.audit,
                annual_recovered_water_kg=network_audit['annual_recovered_water_kg_by_zone'][zid]) for zid,supply in supplies.items()}
        if any(network_audit['supersaturated_hours_by_zone'].values()) and not feedback:
            raise ValueError('Společná vlhkostní bilance vyžaduje doložený model kondenzace nebo odvlhčení.')
    else:
        balances={zid:penb_moisture.calculate(request) for zid,request in requests.items()}
    carriers={};audit={}
    for zid,record in zones.items():
        spec=record.humidity_design
        profile=profiles[zid]
        balance=balances[zid]
        supersaturated=balance['supersaturated_hours_without_condensation_model']
        if supersaturated and network is None and spec.room_effects is None:
            raise ValueError(f'{zid}: místní vlhkostní bilance vyžaduje doložený model kondenzace nebo úpravy odvlhčením.')
        directions={}
        convective=np.zeros(YEAR)
        radiant=np.zeros(YEAR)
        equipment_boundary=np.zeros(YEAR)
        for direction,efficiency in EFFICIENCY.items():
            carrier=getattr(spec,direction+'_carrier')
            if carrier is None:
                continue
            carrier='electricity' if reference else carrier
            need=np.array([hour[direction+'_need_kwh'] for hour in balance['hourly']])
            delivery=need/efficiency
            carriers.setdefault(carrier,np.zeros(YEAR))
            carriers[carrier]+=delivery
            directions[direction]=dict(carrier=carrier,efficiency=efficiency,
                useful_need_kwh=math.fsum(need),delivered_kwh=math.fsum(delivery))
            if spec.room_effects is not None:
                effect=spec.room_effects[direction]
                water_key='ideal_added_moisture_kg' if direction=='humidification' else 'ideal_removed_moisture_kg'
                water=np.array([hour[water_key] for hour in balance['hourly']])
                air_heat=water*effect.convective_kwh_per_kg
                surface_heat=water*effect.radiant_kwh_per_kg
                convective+=air_heat
                radiant+=surface_heat
                room_latent=need if direction=='humidification' else -need
                equipment_boundary+=delivery-room_latent-air_heat-surface_heat
        audit[zid]=dict(directions=directions,source_basis=record.source_basis.model_dump(mode='json'),
            design_source_basis=spec.source_basis.model_dump(mode='json'),method=spec.method,
            legal_source=LAW,profile_id=configuration.zones[zid].profile_id,profile_source=profile['source'],
            climate_sha256=penb_climate.EXPECTED_SHA256,moisture_recovery_efficiency=None,
            air_density_kg_m3=density,air_density_source_basis=air['source_basis'],
            material_exchange_method=spec.material_exchange,
            annual_water_balance=balance['annual_or_period_totals'],
            maximum_moisture_balance_error_kg=balance['maximum_moisture_balance_error_kg'])
        if network_audit is not None:
            audit[zid]['air_network']=network_audit
        if zid in supplies:
            audit[zid]['moisture_supply']=network_audit['moisture_supplies_by_zone'][zid]
        if spec.room_effects is not None:
            audit[zid]['room_effects']=dict(convective_w=(convective*1000).tolist(),radiant_w=(radiant*1000).tolist(),
                convective_kwh=math.fsum(convective),radiant_kwh=math.fsum(radiant),
                residual_equipment_boundary_heat_kwh=math.fsum(equipment_boundary),
                supersaturated_hours_without_condensation_model=supersaturated,
                source_basis=spec.room_effects_basis.model_dump(mode='json'))
    return dict(carriers=carriers,audit=audit)


def reporting_rows(configuration,systems):
    zones={zid: row for zid,use in configuration['zones'].items()
           if (row:=raw_reference(use,'humidity')) is not None}
    audit=systems.get('fitout_humidity_by_zone',{})
    if set(zones)!=set(audit):
        raise ValueError('Část G vyžaduje vypočtenou vlhkostní bilanci všech zón s budoucí úpravou.')
    rows=[]
    for zid,record in zones.items():
        design=record['humidity_design']
        zone=audit[zid]
        directions=zone['directions']
        expected={d for d in EFFICIENCY if design[d+'_carrier'] is not None}
        if (expected!=set(directions) or zone['source_basis']!=record['source_basis']
                or zone['design_source_basis']!=design['source_basis']):
            raise ValueError('Vlhkostní bilance části G nesouhlasí s doloženými směry úpravy nebo původem zadání.')
        for direction,entry in directions.items():
            efficiency=EFFICIENCY[direction]
            if (entry['carrier']!=design[direction+'_carrier'] or entry['efficiency']!=efficiency
                    or not math.isclose(entry['useful_need_kwh'],entry['delivered_kwh']*efficiency,abs_tol=1e-8,rel_tol=0.)):
                raise ValueError('Účinnost, potřeba nebo energonositel budoucí úpravy vlhkosti nesouhlasí.')
        rows.append(dict(system_id='fitout',zone_id=zid,future_fitout=True,nominal_input_kw=None,
            humidification_installed=False,dehumidification_installed=False,directions=directions,
            source_basis=zone['design_source_basis'],generation_method='Místní úprava s referenční účinností'))
        active=design.get('active_ahu_priority_basis')
        if active is not None:
            if zone.get('active_ahu_priority_basis')!=active or zone.get('active_supply_role')!='actual':
                raise ValueError('Část G vyžaduje vlastní skutečnou zbytkovou úpravu vlhkosti po aktivním přívodu.')
            rows[-1]['active_ahu_priority_basis']=active
        if (room_first := design.get('room_first_priority')) is not None:
            priority = 'hourly_source_declared_order' if 'local_priority_schedule' in room_first else 'room_then_active_ahu'
            if (zone.get('room_first_priority') != room_first or zone.get('active_supply_role') != 'actual'
                    or zone.get('control_priority') != priority):
                raise ValueError('Část G vyžaduje skutečnou bilanci podle doloženého pořadí úpravy vlhkosti.')
            rows[-1]['room_first_priority_basis'] = room_first['source_basis']
            rows[-1]['control_priority'] = priority
        if bool(design.get('ventilation_moisture'))!=('moisture_supply' in zone):
            raise ValueError('Část G vyžaduje doložený stav nuceného vlhkostního přívodu.')
        if 'moisture_supply' in zone:
            from .penb_pipeline_document_inputs import digest
            inlet=zone['moisture_supply']
            profile=design['ventilation_moisture']['actual']
            if inlet['role']!='actual' or inlet['profile_sha256']!=digest(profile):
                raise ValueError('Část G vyžaduje vlastní skutečný profil zpětného získávání vlhkosti.')
            rows[-1]['moisture_supply']=inlet
        if bool(design.get('room_effects'))!=('room_effects' in zone):
            raise ValueError('Část G vyžaduje vypočtený tepelný účinek úpravy vlhkosti podle zadání.')
        if 'room_effects' in zone:
            from .penb_fitout_humidity_coupling import TOLERANCE_KWH
            room=zone['room_effects']
            coupling=systems.get('fitout_humidity_coupling',{})
            applied=coupling.get('applied_heat_ports',{}).get(zid)
            if (room['source_basis']!=design['room_effects_basis'] or room['supersaturated_hours_without_condensation_model']
                    or coupling.get('role')!='actual' or applied is None
                    or not 0.<=coupling.get('maximum_hourly_room_heat_difference_kwh',math.inf)<TOLERANCE_KWH
                    or any(not math.isclose(room[key],applied[key],abs_tol=YEAR*TOLERANCE_KWH,rel_tol=0.)
                           for key in ('convective_kwh','radiant_kwh'))):
                raise ValueError('Část G vyžaduje uzavřený a doložený tepelný účinek úpravy vlhkosti.')
            rows[-1]['room_effects']=dict(convective_kwh=applied['convective_kwh'],radiant_kwh=applied['radiant_kwh'],
                                         source_basis=room['source_basis'])
    humidity_total=systems['end_uses']['humidity']
    delivered=systems.get('fitout_local_humidity_delivered_kwh',humidity_total)
    if rows and (not 0.<=delivered<=humidity_total+1e-8 or not math.isclose(
            math.fsum(entry['delivered_kwh'] for row in rows for entry in row['directions'].values()),
            delivered,abs_tol=1e-8,rel_tol=0.)):
        raise ValueError('Dodaná energie budoucí úpravy vlhkosti nesouhlasí s částí B protokolu.')
    return rows
