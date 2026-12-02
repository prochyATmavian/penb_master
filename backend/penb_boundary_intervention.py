"""Reporting-only removal of exterior sensible sinks from hourly M2 runs."""

import hashlib
import json
import math

import numpy as np

from . import penb_unconditioned
from .penb_active_ahu_models import background_airflow


FIXED_BOUNDARIES = ('outdoors', 'ground', 'prescribed')


class NonPassiveIntervention(ValueError):
    """A diagnostic cut would invalidate the passive thermal network."""


def _masks(eligible, requested):
    cuts = {}
    for identifier, hours in (requested or {}).items():
        if eligible.count(identifier) != 1 or len(hours) != 8760 or any(type(flag) is not bool for flag in hours):
            raise ValueError('Vypnutí prostupu vyžaduje jedinečnou venkovní vazbu a 8 760 hodinových příznaků.')
        if any(hours):
            cuts[identifier] = tuple(hours)
    return cuts


def active_air_cuts(case, requested):
    if not requested:
        return {}
    if set(requested)-{'ventilation','infiltration','device_ventilation','natural_ventilation','natural_flow_m3_h'}:
        raise ValueError('Neznámá vzduchová větev pro přepočet předchlazení.')
    eligible = [z.id for z in case.zones if z.active_ahu_supply is not None
        and z.active_ahu_supply.role == 'actual']
    direct = {z.id:z for z in case.zones if z.id in eligible or (z.active_ahu_supply is None
        and z.pressure_infiltration is not None
        and not any((z.ventilation_heat_recovery,z.reference_ventilation_recovery,
            z.ventilation_supply_profile,z.passive_balanced_heat_recovery)))}
    ventilation = _masks(eligible,requested.get('ventilation'))
    infiltration = _masks(list(direct),requested.get('infiltration'))
    natural = _masks(list(direct),requested.get('natural_ventilation'))
    by_device = {}
    for zid,masks in (requested.get('device_ventilation') or {}).items():
        zone = direct.get(zid)
        port = zone.active_ahu_supply if zone else None
        if port is None or port.device_supply is None or zid in ventilation:
            raise ValueError('Výpočet po jednotkách vyžaduje oddělené přívody bez souhrnného odebrání.')
        if selected := _masks(list(port.device_supply),masks):
            by_device[zid] = selected
    flows = {}
    for zid,values in (requested.get('natural_flow_m3_h') or {}).items():
        zone = direct.get(zid)
        if zone is None or len(values)!=8760:
            raise ValueError('Přirozené větrání vyžaduje platnou zónu a hodinový průtok.')
        port = zone.active_ahu_supply
        for k,value in enumerate(values):
            background = port.unrecovered_flow_m3_h[k] if port else background_airflow(zone,zone.hours[744+k],744+k)
            if type(value) not in (float,int) or not math.isfinite(value) or not 0.<=value<=background+1e-9:
                raise ValueError('Přirozené větrání překračuje doložený přímý venkovní průtok.')
        if zid in natural or zid in infiltration:
            flows[zid] = tuple(values)
    if natural.keys()-flows.keys():
        raise ValueError('Pro odebrání přirozeného větrání chybí jeho průtok.')
    return {key:value for key,value in dict(ventilation=ventilation,infiltration=infiltration,
        natural_ventilation=natural,natural_flow_m3_h=flows,device_ventilation=by_device).items() if value}


def active_air_by_zone(cuts):
    by_zone = {}
    for path,zones in cuts.items():
        for zid,operand in zones.items():
            by_zone.setdefault(zid,{})[path] = operand
    return by_zone


def active_air_removed(zone, hour, k, cuts):
    """Return the removed diagonal conductance and outdoor-relative forcing."""
    port = zone.active_ahu_supply
    ventilation = cuts.get('ventilation')
    natural_mask,infiltration = cuts.get('natural_ventilation'),cuts.get('infiltration')
    natural = cuts['natural_flow_m3_h'][k] if 'natural_flow_m3_h' in cuts else 0.
    cp = zone.air_capacity_wh_m3k
    conductance = cp*natural if natural_mask and natural_mask[k] else 0.
    forcing = 0.
    if infiltration and infiltration[k]:
        background = port.unrecovered_flow_m3_h[k] if port else background_airflow(zone,hour,744+k)
        conductance += cp*max(0.,background-natural)
    if ventilation and ventilation[k]:
        fresh = cp*port.eligible_flow_m3_h[k]
        conductance += fresh
        forcing += fresh*(port.supply_temperature_c[k]-hour.temperature_c)
    for ident,mask in cuts.get('device_ventilation',{}).items():
        if mask[k]:
            stream = port.device_supply[ident]
            fresh = cp*stream.flow_m3_h[k]
            conductance += fresh
            forcing += fresh*(stream.temperature_c[k]-hour.temperature_c)
    return conductance,forcing


def validate(case, hours_by_surface=None, hours_by_bridge=None, hours_by_buffer=None, hours_by_pressure=None,
             active_outdoor_air_heat_cuts=None):
    if all(value is None for value in (hours_by_surface,hours_by_bridge,hours_by_buffer,hours_by_pressure,
            active_outdoor_air_heat_cuts)):
        return {}, {}, {}, {}, {}, None
    surfaces = [surface.id for zone in case.zones for surface in zone.surfaces if surface.boundary in FIXED_BOUNDARIES]
    requested = hours_by_bridge or {}
    if set(requested) - {'zone', 'operative'}:
        raise ValueError('Neznámý druh venkovní tepelné vazby pro přepočet předchlazení.')
    cuts = _masks(surfaces, hours_by_surface)
    zone = _masks([row.id for row in case.zones if row.thermal_bridges_w_k], requested.get('zone'))
    operative = _masks([link.id for link in case.operative_bridge_links or () if link.zone_b is None], requested.get('operative'))
    buffer_lookup = {buffer.id:buffer for buffer in case.external_unconditioned}
    buffers = {}
    for identifier,masks in (hours_by_buffer or {}).items():
        if identifier not in buffer_lookup:
            raise ValueError('Vypnutí vazby vyžaduje existující nevytápěný prostor.')
        selected = _masks(list(buffer_lookup[identifier].zone_conductance_w_k), masks)
        if selected:
            buffers[identifier] = selected
    payload = dict(surfaces=cuts, zone=zone, operative=operative) if zone or operative else cuts
    if buffers:
        payload = dict(surfaces=cuts, zone=zone, operative=operative, buffers=buffers)
    pressure = _masks([row.id for row in case.zones if row.pressure_infiltration is not None
        and row.active_ahu_supply is None and row.active_ground_airflow_seed is None],hours_by_pressure)
    if pressure:
        payload = dict(surfaces=cuts, zone=zone, operative=operative, buffers=buffers,
            pressure_infiltration_heat=pressure)
    air_cuts = active_air_cuts(case,active_outdoor_air_heat_cuts)
    if air_cuts:
        payload = dict(surfaces=cuts, zone=zone, operative=operative, buffers=buffers,
            pressure_infiltration_heat=pressure,
            active_outdoor_air_heat=air_cuts)
        active_infil = air_cuts.get('infiltration',{})
        pressure = {**pressure,**{z.id:active_infil[z.id] for z in case.zones
            if z.id in active_infil and z.pressure_infiltration is not None}}
    receipt = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest() if payload else None
    for room in case.zones:
        for surface in room.surfaces:
            mask = buffers.get(surface.buffer_id, {}).get(room.id)
            if mask is not None:
                if sum(other.id==surface.id for z in case.zones for other in z.surfaces) != 1:
                    raise ValueError('Přepočet vazby nevytápěného prostoru vyžaduje jedinečná ID ploch.')
                cuts[surface.id] = mask
    return cuts, zone, operative, buffers, pressure, receipt


def result_input(case, thermal, requested):
    """Prove that the temperature field used by M5 used the stated M2 cuts."""
    physical = hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    if requested is None:
        return physical
    receipt = validate(case,requested.get('exterior_conduction_cuts'),requested.get('exterior_bridge_cuts'),
        requested.get('buffer_connection_cuts'),requested.get('pressure_infiltration_heat_cuts'),
        requested.get('active_outdoor_air_heat_cuts'))[-1]
    if thermal.get('exterior_conduction_cut_sha256') != receipt:
        raise ValueError('Active AHU reporting replay has a different thermal cut receipt.')
    return input_identity(physical,receipt)


def pressure_cut_audit(masks):
    return {zid:dict(hours=sum(mask),incoming_mass_kg=0.,outgoing_mass_kg=0.) for zid,mask in masks.items()}


def record_pressure_cut(audit, row):
    audit['incoming_mass_kg'] += row['infiltration_mass_kg_h']
    audit['outgoing_mass_kg'] += row['exfiltration_mass_kg_h']


def buffer_step(buffer, month, index, outdoor, previous, masks):
    cut_hour = (index-744)%8760
    disconnected = tuple(zone for zone,mask in masks.items() if mask[cut_hour])
    if not disconnected:
        return penb_unconditioned.step(buffer,month,index,outdoor,previous)
    remaining = {zone:series for zone,series in buffer.zone_conductance_w_k.items() if zone not in disconnected}
    if remaining:
        if not any(values[month-1]>0 for values in remaining.values()):
            raise NonPassiveIntervention('Po odpojení nemá zbývající vazba nevytápěného prostoru doložený kladný měrný tok.')
        reduced = buffer.model_copy(update={'zone_conductance_w_k':remaining})
        row = penb_unconditioned.step(reduced,month,index,outdoor,{zone:previous[zone] for zone in remaining})
    else:
        # The detached algebraic node has no path back to the solved rooms.
        external = buffer.external_conductance_w_k[month-1]
        temperature = outdoor+buffer.direct_gains_w[index]/external if external else outdoor
        if not math.isfinite(temperature):
            temperature = outdoor
        row = dict(temperature_c=temperature,limiting_reduction_w=0.,
            unlimited_algebraic_balance_error_w=0.,detached_for_reporting=True)
    return dict(row,disconnected_zones=disconnected)


def require_passive(matrix):
    tolerance = 64*np.finfo(float).eps*len(matrix)*max(1., np.linalg.norm(matrix, ord=np.inf))
    if np.linalg.eigvalsh(matrix)[0] < -tolerance:
        raise NonPassiveIntervention('Vypnutí venkovní vazby by porušilo pasivitu zbývajícího tepelného prostupu.')


def input_identity(physical_sha256, cut_sha256):
    if cut_sha256 is None:
        return physical_sha256
    return hashlib.sha256(f'exterior-conduction-cut-v1:{physical_sha256}:{cut_sha256}'.encode()).hexdigest()
